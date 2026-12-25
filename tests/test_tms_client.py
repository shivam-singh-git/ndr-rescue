"""Tests for the TMS client, run against the fake TMS with a fake clock."""

import datetime
import unittest
from unittest import mock

from app import tms_client
from tests import fake_tms


def fixed_today():
    """Return a fixed Friday, so that the date rules give the same result every day."""
    return datetime.date(2026, 12, 25)


def make_event(number):
    """Build one NDR item with its own AWB."""
    return {
        "ndr_id": "NDR%05d" % number, "awb": "DLV%06d" % number, "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "No answer at door",
        "attempt_no": 1, "attempted_at": "2026-12-25T05:00:00.000Z", "payment_mode": "COD", "cod_amount": 399,
        "customer": {"name": "Test Person", "phone": "9000000001", "preferred_language": "hi"},
        "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


class FakeClock:
    """A clock that moves only when something sleeps, so that no test really waits."""

    def __init__(self):
        """Start at an arbitrary time with no sleeps recorded."""
        self.time = 1000.0
        self.sleeps = []

    def now(self):
        """Return the pretended time."""
        return self.time

    def sleep(self, seconds):
        """Record the wait and move the time forward."""
        self.sleeps.append(seconds)
        self.time += seconds


class ClientTest(unittest.TestCase):
    """Client calls against a running fake TMS."""

    def setUp(self):
        """Start a fresh fake TMS and a client that never really waits."""
        events = [make_event(number) for number in range(120)]
        self.fake = fake_tms.FakeTms(ndr_events=events, today=fixed_today)
        base_url = self.fake.start()
        self.clock = FakeClock()
        limiter = tms_client.RateLimiter(limit=1000, clock=self.clock.now, sleep=self.clock.sleep)
        self.client = tms_client.TmsClient(
            self.fake.API_KEY, base_url=base_url, limiter=limiter,
            sleep=self.clock.sleep, random_fraction=lambda: 1.0)

    def tearDown(self):
        """Stop the fake TMS."""
        self.fake.stop()

    def count_reattempts(self, awb):
        """Count the booked re-attempts in the timeline, where a double booking would show."""
        timeline = self.fake.shipment(awb)["timeline"]
        return [entry["event"] for entry in timeline].count("REATTEMPT_SCHEDULED")

    def book(self, key, date="2026-12-26"):
        """Book a re-attempt on the second shipment."""
        return self.client.schedule_reattempt("DLV000001", date, "evening", "call first", key)

    def test_read_succeeds(self):
        """A plain read returns the shipment."""
        shipment = self.client.get_shipment("DLV000001")
        self.assertEqual(shipment["status"], "NDR")

    def test_two_failures_then_success(self):
        """Two 500s are retried with growing waits."""
        self.fake.fail_next(2)
        self.client.get_shipment("DLV000001")
        self.assertEqual(len(self.fake.requests), 3)
        self.assertEqual(self.clock.sleeps, [0.5, 1.0])

    def test_gives_up_after_five_requests(self):
        """A lasting failure ends in a retryable error, with no wait after the last attempt."""
        self.fake.fail_next(5)
        with self.assertRaises(tms_client.TmsError) as caught:
            self.client.get_shipment("DLV000001")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(caught.exception.status, 500)
        self.assertEqual(len(self.fake.requests), 5)
        self.assertEqual(self.clock.sleeps, [0.5, 1.0, 2.0, 4.0])

    def test_422_is_not_retried(self):
        """A refused write is raised at once with its code."""
        with self.assertRaises(tms_client.TmsError) as caught:
            self.book("key-sunday", date="2026-12-27")
        self.assertEqual(caught.exception.code, "SUNDAY")
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(len(self.fake.requests), 1)

    def test_429_waits_for_retry_after(self):
        """The client waits as long as the server asks."""
        self.fake.rate_limit_next(1, retry_after=8)
        self.client.get_shipment("DLV000001")
        self.assertEqual(self.clock.sleeps, [8.0])

    def test_lost_response_books_once(self):
        """The retry carries the same key, so there is one booking."""
        self.fake.lose_response_next(1)
        answer = self.book("key-lost")
        self.assertEqual(answer["status"], "REATTEMPT_SCHEDULED")
        self.assertEqual(self.count_reattempts("DLV000001"), 1)
        keys = [request["idempotency_key"] for request in self.fake.requests]
        self.assertEqual(keys, ["key-lost", "key-lost"])

    def test_verify_read_turns_lost_responses_into_success(self):
        """When every answer is lost, reading the shipment shows that the write landed."""
        self.fake.lose_response_next(5)
        answer = self.book("key-all-lost")
        self.assertEqual(answer["status"], "REATTEMPT_SCHEDULED")
        self.assertEqual(self.count_reattempts("DLV000001"), 1)
        self.assertEqual(self.fake.requests[-1]["method"], "GET")

    def test_write_that_never_landed_raises(self):
        """The verify read must not report success for a write that was not applied."""
        self.fake.fail_next(5)
        with self.assertRaises(tms_client.TmsError) as caught:
            self.book("key-failed")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(self.count_reattempts("DLV000001"), 0)

    def test_write_without_key_sends_nothing(self):
        """A write that could be doubled is refused before it leaves."""
        with self.assertRaises(ValueError):
            self.book("")
        self.assertEqual(self.fake.requests, [])

    def test_iter_ndr_walks_all_pages(self):
        """120 events arrive over three pages."""
        items = list(self.client.iter_ndr())
        self.assertEqual(len(items), 120)
        self.assertEqual(len(self.fake.requests), 3)

    def test_get_ndr_unknown_awb(self):
        """An unknown AWB is not an error."""
        self.assertIsNone(self.client.get_ndr("NOPE"))

    def test_check_pincode_for_bad_text(self):
        """Five digits and letters are both reported as not valid."""
        for text in ("40002", "abcdef"):
            answer = self.client.check_pincode(text)
            self.assertFalse(answer["valid"])
            self.assertFalse(answer["serviceable"])

    def test_log_holds_no_key_and_no_bodies(self):
        """Logs are shared more widely than secrets and customer data may be."""
        self.fake.fail_next(1)
        with self.assertLogs("tms", level="INFO") as captured:
            self.client.schedule_reattempt("DLV000001", "2026-12-26", "evening", "private-note", "key-log")
        self.assertEqual(len(captured.output), 2)
        text = "\n".join(captured.output)
        self.assertIn("500 attempt 1", text)
        self.assertNotIn(self.fake.API_KEY, text)
        # The first is in the request body, the second in the answer.
        self.assertNotIn("private-note", text)
        self.assertNotIn("Civil Lines", text)

    def test_city_only_change_that_never_landed_raises(self):
        """The verify read compares the city, so the old city is not reported as done."""
        # The stored address needs a landmark, or the match fails before it reaches the city.
        self.client.update_address("DLV000001", "108, Civil Lines", "SBI ATM", "Mumbai", "400021", "key-first")
        self.fake.fail_next(5)
        with self.assertRaises(tms_client.TmsError) as caught:
            self.client.update_address("DLV000001", "108, Civil Lines", "SBI ATM", "Chennai", "400021", "key-city")
        self.assertTrue(caught.exception.retryable)

    def test_get_ndr_empty_awb_sends_nothing(self):
        """An empty AWB must never return another customer's NDR."""
        self.assertIsNone(self.client.get_ndr(""))
        self.assertEqual(self.fake.requests, [])

    def test_empty_success_answer_to_a_post_is_not_resent(self):
        """A 204 means done, so sending the webhook again could register it twice."""
        with mock.patch("urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.status = 204
            response.read.return_value = b""
            answer = self.client.register_webhook("https://example.test/hook")
        self.assertEqual(answer, {})
        self.assertEqual(urlopen.call_count, 1)

    def test_bad_idempotency_key_sends_nothing(self):
        """A key the HTTP library cannot send is a caller mistake, not a network error."""
        for key in ("bad key", "line\nbreak", "\u0915", "x" * 81):
            with self.assertRaises(ValueError):
                self.book(key)
        self.assertEqual(self.fake.requests, [])

    def test_request_that_cannot_be_built_is_not_retried(self):
        """Only a bad answer is retried, never a bad request."""
        with self.assertRaises(ValueError):
            self.client.request("GET", "/v1/shipments/\u0915")
        self.assertEqual(self.clock.sleeps, [])

    def test_retry_after_is_capped(self):
        """A huge header does not block the caller for minutes."""
        self.fake.rate_limit_next(1, retry_after=600)
        self.client.get_shipment("DLV000001")
        self.assertEqual(self.clock.sleeps, [30.0])

    def test_fake_closes_a_booked_ndr(self):
        """The fake moves a booked NDR to the closed list, as the real TMS does."""
        self.assertNotIn("payment_link", self.client.get_shipment("DLV000001"))
        self.book("key-close")
        self.assertEqual(self.client.get_ndr("DLV000001")["status"], "closed")
        closed = list(self.client.iter_ndr(status="closed"))
        self.assertEqual([item["awb"] for item in closed], ["DLV000001"])


class RateLimiterTest(unittest.TestCase):
    """The limiter on its own, with a fake clock."""

    def make_limiter(self, reserve):
        """Build a small limiter on a new fake clock."""
        self.clock = FakeClock()
        return tms_client.RateLimiter(
            limit=3, window_seconds=60.0, reserve=reserve, clock=self.clock.now, sleep=self.clock.sleep)

    def test_window_slides(self):
        """A full window frees one place when its oldest call turns 60 seconds old."""
        limiter = self.make_limiter(reserve=0)
        for number in range(3):
            self.assertEqual(limiter.acquire(), 0.0)
            self.clock.time += 10.0
        self.assertEqual(limiter.acquire(), 30.0)
        self.assertEqual(limiter.acquire(), 10.0)

    def test_low_priority_leaves_the_reserve_free(self):
        """A background call waits while a live call still passes."""
        limiter = self.make_limiter(reserve=1)
        limiter.acquire()
        limiter.acquire()
        self.assertEqual(limiter.acquire(low_priority=True), 60.0)
        self.assertEqual(limiter.acquire(), 0.0)

    def test_one_limiter_per_key(self):
        """Clients with the same key share one budget."""
        self.assertIs(tms_client.limiter_for("key-a"), tms_client.limiter_for("key-a"))
        self.assertIsNot(tms_client.limiter_for("key-a"), tms_client.limiter_for("key-b"))


if __name__ == "__main__":
    unittest.main()
