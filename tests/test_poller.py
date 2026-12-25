"""Tests of the poller: its cursor, its limits and that no NDR gets two conversations."""

import datetime
import unittest

from app.agent import Agent
from app.db import Database
from app.poller import poll_new_ndrs
from app.tms_client import RateLimiter, TmsClient
from tests.fake_tms import FakeTms
from tests.test_agent import ndr


def done(seen, started, page, skipped=0, other_brand=0, **more):
    """Build the result that a poll reports."""
    return dict(more, seen=seen, started=started, skipped=skipped, other_brand=other_brand, page=page)


class PollerTest(unittest.TestCase):
    """120 open NDRs make three pages."""

    def setUp(self):
        """Wire the poller to a fake TMS."""
        events = [ndr(number, "98%08d" % number) for number in range(120)]
        self.tms = FakeTms(events, today=lambda: datetime.date(2026, 12, 25))
        base_url = self.tms.start()
        self.addCleanup(self.tms.stop)
        limiter = RateLimiter(limit=100000, reserve=0)
        self.client = TmsClient("test-key", base_url=base_url, limiter=limiter, sleep=lambda seconds: None)
        self.agent = Agent(Database("sqlite:///:memory:"), lambda key: self.client)
        self.cursor = {"page": 1}

    def poll(self, max_new=20, max_pages=3, brands=()):
        """Run one poll with the kept cursor."""
        return poll_new_ndrs(self.agent, self.client, "test-key", self.cursor, max_new, max_pages, brands)

    def conversations(self):
        """Count the conversations."""
        return len(self.agent.list_conversations(limit=1000))

    def test_limit_inside_a_page_keeps_the_cursor(self):
        """The page is read again and the next items follow."""
        self.assertEqual(self.poll(), done(20, 20, 1))
        self.assertEqual(self.poll(), done(40, 20, 1))

    def test_limit_at_the_end_of_a_page_moves_on(self):
        """A page that was fully handled is passed."""
        self.assertEqual(self.poll(max_new=50), done(50, 50, 2))

    def test_page_limit(self):
        """One page per call."""
        self.assertEqual(self.poll(max_new=200, max_pages=1), done(50, 50, 2))
        self.assertEqual(len(self.tms.requests), 1)

    def test_end_of_the_list_returns_to_page_one(self):
        """The next call sweeps again."""
        self.assertEqual(self.poll(max_new=200), done(120, 120, 1))

    def test_only_pilot_brands_get_a_conversation(self):
        """The others are counted and left alone."""
        self.assertEqual(self.poll(max_new=200, brands=("boAt",)), done(120, 0, 1, other_brand=120))
        self.assertEqual(self.conversations(), 0)

    def test_other_brands_do_not_use_up_the_limit(self):
        """The limit counts new conversations only."""
        real_request = self.client.request

        def mixed(method, path, **options):
            """Give the first ten items of each page another brand."""
            answer = real_request(method, path, **options)
            for item in answer["data"][:10]:
                item["brand"] = "Snitch"
            return answer

        self.client.request = mixed
        self.assertEqual(self.poll(max_new=5, brands=("Plum",)), done(15, 5, 1, other_brand=10))

    def test_brand_names_ignore_case(self):
        """PLUM is Plum."""
        self.assertEqual(self.poll(brands=("PLUM",)), done(20, 20, 1))

    def test_one_bad_ndr_is_skipped(self):
        """The others start, and only the type and the NDR id are logged."""
        real_start = self.agent.start_with_ndr

        def start(item, api_key):
            """Fail on one item."""
            if item["ndr_id"] == "N1":
                raise ValueError("private words")
            return real_start(item, api_key)

        self.agent.start_with_ndr = start
        with self.assertLogs("poller", "WARNING") as logs:
            result = self.poll(max_new=200)
        self.assertEqual(result, done(120, 119, 1, skipped=1))
        self.assertIn("N1: ValueError", logs.output[0])
        self.assertNotIn("private", logs.output[0])

    def test_no_conversation_twice(self):
        """Many polls give one conversation per NDR."""
        started = sum(self.poll()["started"] for _ in range(12))
        self.assertEqual(started, 120)
        self.assertEqual(self.conversations(), 120)

    def test_sweep_finds_what_a_page_shift_hid(self):
        """NDRs that close between two polls move later items to earlier pages."""
        self.poll(max_new=50)
        for number in range(10):
            self.client.confirm_rto("AWB%d" % number, "customer_declined", "key-%d" % number)
        for _ in range(3):
            self.poll(max_new=200)
        self.assertEqual(self.conversations(), 120)

    def test_cursor_past_the_end(self):
        """A list that shrank sends the cursor back."""
        self.cursor["page"] = 9
        self.assertEqual(self.poll(), done(0, 0, 1))

    def test_tms_error_keeps_what_was_done(self):
        """The error is reported and the cursor stays on the failed page."""
        self.cursor["page"] = 2
        self.tms.fail_next(20)
        self.assertEqual(self.poll(), done(0, 0, 2, error="INTERNAL"))

    def test_tms_error_on_a_later_page(self):
        """The first page counts, and the cursor is on the second."""
        real_request = self.client.request

        def fail_after_first_page(method, path, **options):
            """Answer page one, then break the TMS."""
            answer = real_request(method, path, **options)
            self.tms.fail_next(20)
            return answer

        self.client.request = fail_after_first_page
        result = self.poll(max_new=200)
        self.assertEqual((result["started"], result["page"], result["error"]), (50, 2, "INTERNAL"))


if __name__ == "__main__":
    unittest.main()
