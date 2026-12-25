"""Tests of the agent against the fake TMS, with a clock moved by hand."""

import datetime
import threading
import unittest
from unittest import mock

from app.agent import Agent, ConversationNotFound, NdrNotFound
from app.db import Database
from app.tms_client import RateLimiter, TmsClient
from tests.fake_tms import FakeTms

ADDRESS = "It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode "


def ndr(number, phone, language="en", city="Pune", reason="CUSTOMER_NOT_REACHABLE"):
    """Build one NDR item."""
    return {
        "ndr_id": "N%d" % number, "awb": "AWB%d" % number, "brand": "Plum", "reason_code": reason,
        "attempted_at": "2026-12-25T03:00:00.000Z", "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": phone, "preferred_language": language},
        "address": {"line1": "17, Old Temple Road", "city": city, "pincode": "400021"},
        "items": [{"sku": "S", "name": "Kurta", "qty": 1}],
    }


class AgentTest(unittest.TestCase):
    """Every branch of the conversation."""

    def setUp(self):
        """Wire an agent to a fake TMS on Friday 10:00 IST."""
        self.moment = datetime.datetime(2026, 12, 25, 4, 30, tzinfo=datetime.timezone.utc)
        events = [ndr(1, "9811111111"), ndr(2, "9811111111"), ndr(3, "9822222222", None, "Chennai", "SOMETHING")]
        self.tms = FakeTms(events, today=lambda: datetime.date(2026, 12, 25))
        base_url = self.tms.start()
        self.addCleanup(self.tms.stop)
        limiter = RateLimiter(limit=100000, reserve=0)
        self.agent = Agent(Database("sqlite:///:memory:"), lambda key: TmsClient(
            key, base_url=base_url, limiter=limiter, sleep=lambda seconds: None), now=lambda: self.moment)
        self.conversation_id = self.agent.start("AWB1", "test-key")["conversation_id"]

    def say(self, *texts):
        """Send messages and return the texts of the last reply."""
        for text in texts:
            answer = self.agent.receive(self.conversation_id, text)
        return [message["text"] for message in answer["messages"]]

    def view(self):
        """Return the current conversation."""
        return self.agent.conversation(self.conversation_id)

    def wait(self, seconds):
        """Move the clock and tick."""
        self.moment += datetime.timedelta(seconds=seconds)
        return self.agent.tick()

    def booked(self, event):
        """Count an event in the TMS timeline of the first shipment."""
        return len([entry for entry in self.tms.shipment("AWB1")["timeline"] if entry["event"] == event])

    def test_start_twice_sends_one_opener(self):
        """The same conversation comes back."""
        again = self.agent.start("AWB1", "test-key")
        self.assertEqual(again["conversation_id"], self.conversation_id)
        self.assertEqual(len(self.view()["messages"]), 1)
        self.assertEqual(len(again["messages"]), 1)

    def test_start_with_ndr_creates_without_a_tms_call(self):
        """The caller's item is enough, and only the first call reports created."""
        calls_before = len(self.tms.requests)
        first = self.agent.start_with_ndr(ndr(9, "9833333333"), "test-key")
        again = self.agent.start_with_ndr(ndr(9, "9833333333"), "test-key")
        self.assertEqual(len(self.tms.requests), calls_before)
        self.assertEqual(set(first), {"conversation_id", "messages", "created"})
        self.assertTrue(first["created"])
        self.assertFalse(again["created"])
        self.assertEqual(again["conversation_id"], first["conversation_id"])
        self.assertEqual(len(again["messages"]), 1)

    def test_start_returns_only_id_and_messages(self):
        """The created flag stays out of the answer of start."""
        self.assertEqual(set(self.agent.start("AWB1", "test-key")), {"conversation_id", "messages"})

    def test_language_by_city_and_unknown_reason(self):
        """Chennai without a preference gets Tamil."""
        started = self.agent.start("AWB3", "test-key")
        self.assertIn("வணக்கம்", started["messages"][0]["text"])

    def test_unknown_ids(self):
        """Both lookups raise their own error."""
        with self.assertRaises(NdrNotFound):
            self.agent.start("NOPE", "test-key")
        with self.assertRaises(ConversationNotFound):
            self.agent.receive("c0000000000000000", "hello")

    def test_reattempt_is_booked_after_yes(self):
        """Nothing is written before the yes."""
        self.say("tomorrow evening")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 0)
        self.say("yes")
        self.assertEqual(self.tms.shipment("AWB1")["next_attempt"], {"date": "2026-12-26", "slot": "evening"})
        self.assertEqual(self.view()["outcome"], "reattempt")

    def test_day_and_slot_in_two_messages(self):
        """The parts add up."""
        self.say("please come tomorrow")
        self.say("evening")
        self.assertEqual(self.view()["state"], "awaiting_confirmation")

    def test_slot_alone_asks_for_the_day(self):
        """A missing day is asked for."""
        self.assertIn("Which day", self.say("evening")[0])

    def test_sunday_moves_to_monday(self):
        """No delivery on a Sunday."""
        self.assertIn("Mon 28 Dec", self.say("day after tomorrow evening")[0])
        self.say("yes")
        self.assertEqual(self.tms.shipment("AWB1")["next_attempt"]["date"], "2026-12-28")

    def test_slot_that_passed_before_the_yes(self):
        """The slot is checked again at confirmation time."""
        self.say("today morning")
        self.moment += datetime.timedelta(hours=2)
        self.assertIn("Sat 26 Dec", self.say("yes")[0])
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 0)

    def test_lost_response_books_once(self):
        """The retry reuses the key."""
        self.say("tomorrow evening")
        self.tms.lose_response_next(1)
        self.say("yes")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)
        self.assertEqual(self.view()["state"], "resolved")

    def test_tms_down_goes_to_a_human(self):
        """An honest reply and no booking."""
        self.say("tomorrow evening")
        self.tms.fail_next(40)
        self.assertIn("could not save", self.say("yes")[0])
        self.assertEqual(self.view()["state"], "needs_human")

    def test_refused_write_asks_again(self):
        """A 422 reopens the conversation."""
        self.say("tomorrow evening")
        self.tms.fail_next(1, status=422)
        self.say("yes")
        self.assertEqual((self.view()["state"], self.view()["pending"]), ("open", None))

    def test_refused_rto_is_handed_off(self):
        """Nothing to ask again for."""
        self.say("cancel it")
        self.tms.fail_next(1, status=422)
        self.say("yes")
        self.assertEqual(self.view()["state"], "needs_human")

    def test_address_update(self):
        """A bad pincode is refused, then the corrected one is confirmed."""
        self.assertIn("999999", self.say(ADDRESS + "999999")[0])
        self.say("Sorry, it is 560038", "yes")
        self.assertEqual(self.tms.shipment("AWB1")["address"]["line1"], "Flat 302, Shanti Apartments, Sector 21")
        self.assertEqual(self.booked("ADDRESS_UPDATED"), 1)

    def test_short_pincode_and_missing_parts(self):
        """Each missing part is asked for."""
        self.assertIn("40002 is not", self.say(ADDRESS + "40002")[0])
        self.assertEqual(self.view()["pending"]["line1"], "Flat 302, Shanti Apartments, Sector 21")

    def test_missing_landmark_then_given(self):
        """The reply that the question suggests is understood."""
        self.assertIn("landmark", self.say("12 MG Road, 560038")[0])
        self.say("near City Mall, 560038")
        self.assertEqual(self.view()["state"], "awaiting_confirmation")

    def test_pincode_only_asks_for_the_address(self):
        """A pincode is not an address."""
        self.assertIn("house or flat", self.say("560038")[0])

    def test_prepaid_and_rto(self):
        """Both need a yes."""
        self.say("I will pay by UPI", "yes")
        self.assertEqual(self.tms.shipment("AWB1")["payment_mode"], "PREPAID_PENDING")
        self.assertEqual(self.view()["outcome"], "prepaid")

    def test_rto(self):
        """The order goes back."""
        self.say("I never ordered this", "yes")
        self.assertEqual(self.tms.shipment("AWB1")["status"], "RTO_CONFIRMED")

    def test_no_forgets_the_action(self):
        """Back to open."""
        self.say("cancel it", "no")
        self.assertEqual((self.view()["state"], self.view()["pending"]), ("open", None))

    def test_after_resolved_one_handoff(self):
        """A finished booking is never changed."""
        self.say("tomorrow evening", "yes")
        self.assertEqual(len(self.say("tomorrow morning")), 1)
        self.assertEqual(self.say("yes"), [])
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)

    def test_repeated_yes_keeps_the_booking_finished(self):
        """An echo of the confirmation changes nothing."""
        self.say("tomorrow evening", "yes")
        self.assertEqual(self.say("yes"), [])
        self.assertEqual(self.view()["state"], "resolved")

    def restart(self, **settings):
        """Replace the agent by a new one on the same database, as after a crash."""
        self.agent = Agent(self.agent.database, self.agent.tms_for_key, now=self.agent.now, settings=settings)

    def crash_after_write(self, *texts):
        """Confirm, and die after the TMS accepted the write and before the result was saved."""
        with mock.patch.object(Agent, "_finish_write", side_effect=RuntimeError("process died")):
            with self.assertRaises(RuntimeError):
                self.say(*texts)
        self.restart(api_keys=["test-key"])

    def test_crash_during_a_write_books_once(self):
        """The yes after the restart reuses the key, even when the slot has passed since."""
        self.crash_after_write("today morning", "yes")
        self.moment += datetime.timedelta(hours=2)
        self.say("yes")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)
        self.assertEqual(self.view()["state"], "resolved")

    def test_same_choice_after_a_crash_keeps_the_key(self):
        """Saying the same thing again is not a new booking."""
        self.crash_after_write("tomorrow evening", "yes")
        self.say("tomorrow evening", "yes")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)

    def test_new_choice_after_a_crash_gets_a_new_key(self):
        """A changed action must not replay the old answer."""
        self.crash_after_write("tomorrow evening", "yes")
        self.say("tomorrow morning", "yes")
        self.assertEqual(self.tms.shipment("AWB1")["next_attempt"]["slot"], "morning")

    def test_failed_opt_out_is_sent_again_after_a_restart(self):
        """The TMS learns of the STOP on a later tick."""
        self.tms.fail_next(40)
        self.say("STOP")
        self.tms.fail_next(0)
        self.restart(api_keys=["test-key"])
        self.agent.tick()
        self.assertTrue(self.tms.shipment("AWB1")["opted_out"])

    def test_write_after_a_restart_with_loaded_keys(self):
        """A confirmed booking still goes through."""
        self.say("tomorrow evening")
        self.restart(api_keys=["test-key"])
        self.say("yes")
        self.assertEqual(self.view()["state"], "resolved")

    def test_api_key_survives_a_restart(self):
        """The new agent finds the key in the database."""
        self.say("tomorrow evening")
        self.restart()
        self.say("yes")
        self.assertEqual(self.view()["state"], "resolved")

    def test_no_after_a_crash_keeps_the_key(self):
        """A no and then the same choice is still one booking."""
        self.crash_after_write("tomorrow evening", "yes")
        self.say("no", "tomorrow evening", "yes")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)

    def test_takeover_after_a_crash_keeps_the_key(self):
        """The desk stepping in does not lose the key."""
        self.crash_after_write("tomorrow evening", "yes")
        self.agent.take_over(self.conversation_id)
        self.agent.hand_back(self.conversation_id)
        self.say("tomorrow evening", "yes")
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)

    def test_stop_after_a_booking_keeps_the_outcome(self):
        """The delivery stays rescued."""
        self.say("tomorrow evening", "yes", "STOP")
        self.assertEqual((self.view()["state"], self.view()["outcome"]), ("opted_out", "reattempt"))

    def test_bare_answers_to_address_questions(self):
        """A landmark and a house line are read without any marker."""
        self.say("pincode is 560038, near City Mall", "12 MG Road")
        self.assertEqual(self.view()["pending"]["line1"], "12 MG Road")
        self.say("no", "12 MG Road, 560038", "SBI ATM")
        self.assertEqual(self.view()["pending"]["landmark"], "SBI ATM")
        self.assertEqual(self.view()["state"], "awaiting_confirmation")

    def test_another_intent_is_not_an_answer(self):
        """A clear wish wins over the open question."""
        self.say("12 MG Road, 560038", "cancel it")
        self.assertEqual(self.view()["pending"], {"kind": "rto"})

    def test_weekday_and_date(self):
        """Both become a date, and a Sunday moves."""
        self.assertIn("Mon 28 Dec", self.say("Monday evening")[0])
        self.assertIn("Sat 26 Dec", self.say("26th morning")[0])
        self.assertIn("Mon 28 Dec", self.say("Sunday morning")[0])

    def test_write_refused_as_opted_out(self):
        """The TMS knows of a STOP that we missed, so we go silent."""
        self.say("tomorrow evening")
        self.agent.tms_for_key("test-key").opt_out("AWB1", "other-channel")
        self.assertEqual(self.say("yes"), [])
        self.assertEqual(self.view()["state"], "opted_out")

    def test_refused_address_write(self):
        """A 422 on the address reopens the conversation."""
        self.say(ADDRESS + "560038")
        self.tms.fail_next(1, status=422)
        self.assertIn("560038", self.say("yes")[0])
        self.assertEqual((self.view()["state"], self.view()["pending"]), ("open", None))

    def test_tms_down_during_the_pincode_check(self):
        """An honest reply and the desk takes over."""
        self.tms.fail_next(40)
        self.assertIn("could not save", self.say(ADDRESS + "560038")[0])
        self.assertEqual(self.view()["state"], "needs_human")

    def test_opted_out_through_another_conversation(self):
        """The same phone is silent everywhere."""
        other = self.agent.start("AWB2", "test-key")["conversation_id"]
        self.say("STOP")
        self.assertEqual(self.agent.receive(other, "tomorrow")["messages"], [])
        self.assertEqual(self.agent.conversation(other)["state"], "opted_out")

    def test_address_without_a_pincode(self):
        """The pincode is asked for."""
        self.assertIn("pincode", self.say("House 14, Lane 4, near SBI ATM")[0])

    def test_two_messages_at_once(self):
        """Parallel yes messages give one booking."""
        self.say("tomorrow evening")
        threads = [threading.Thread(target=self.say, args=("yes",)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.booked("REATTEMPT_SCHEDULED"), 1)

    def test_abuse_closes_without_a_write(self):
        """Polite end with the ops contact."""
        self.assertIn("support@dellivery.example", self.say("you idiots")[0])
        self.assertEqual(self.view()["state"], "closed")
        self.assertEqual(self.say("hello"), [])

    def test_promise_request(self):
        """No promise, conversation stays open."""
        self.say("give me a discount")
        self.assertEqual(self.view()["state"], "open")

    def test_stop_covers_later_conversations(self):
        """One STOP silences the phone."""
        self.assertEqual(len(self.say("STOP")), 1)
        self.assertTrue(self.tms.shipment("AWB1")["opted_out"])
        self.assertEqual(self.agent.start("AWB2", "test-key")["messages"], [])

    def test_stop_after_resolved_and_closed(self):
        """STOP is honoured even where we stay silent."""
        self.say("you idiots")
        self.assertEqual(self.say("STOP"), [])
        self.assertTrue(self.tms.shipment("AWB1")["opted_out"])

    def test_stop_when_the_tms_is_down(self):
        """The customer is silenced anyway."""
        self.tms.fail_next(40)
        self.say("STOP")
        self.assertEqual(self.view()["state"], "opted_out")
        with self.assertRaises(ValueError):
            self.agent.send_as_human(self.conversation_id, "hi")

    def test_three_unclear_messages(self):
        """The third goes to the desk."""
        self.say("hello", "hello", "hello")
        self.assertEqual((self.view()["state"], self.view()["outcome"]), ("needs_human", "handed_to_ops"))

    def test_understood_message_resets_the_count(self):
        """Only messages in a row count."""
        self.say("hello", "hello", "tomorrow", "hello", "hello")
        self.assertEqual(self.view()["state"], "open")

    def test_one_reminder_then_ops(self):
        """Silence ends with the desk."""
        self.assertEqual(self.wait(1800), {"reminders": 1, "handed_to_ops": 0})
        self.assertEqual(self.wait(60), {"reminders": 0, "handed_to_ops": 0})
        self.assertEqual(self.wait(3600), {"reminders": 0, "handed_to_ops": 1})
        self.assertEqual(self.view()["outcome"], "no_reply")

    def test_takeover(self):
        """The agent is silent until handed back."""
        self.agent.take_over(self.conversation_id)
        self.assertEqual(self.say("hello"), [])
        self.agent.send_as_human(self.conversation_id, "This is the desk")
        self.agent.hand_back(self.conversation_id)
        self.assertEqual(len(self.say("tomorrow morning")), 1)

    def test_list_and_timeline(self):
        """Filters work and events hold no message text."""
        self.say("tomorrow evening")
        rows = self.agent.list_conversations(state="awaiting_confirmation", brand="Plum")
        self.assertEqual([row["id"] for row in rows], [self.conversation_id])
        self.assertNotIn("tomorrow", " ".join(event["detail"] for event in self.view()["events"]))

    def test_logs_hold_nothing_personal(self):
        """No name, address, pincode or key in any log line."""
        with self.assertLogs(level="DEBUG") as logs:
            self.say(ADDRESS + "560038", "yes")
        output = "\n".join(logs.output)
        for secret in ("Asha", "Shanti", "560038", "test-key", "9811111111"):
            self.assertNotIn(secret, output)
