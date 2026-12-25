"""Tests of the LLM helper, of the agent that uses it and of the eval script. No real LLM is called."""

import contextlib
import datetime
import importlib.util
import io
import json
import os
import tempfile
import unittest

from app import llm
from app.agent import Agent
from app.db import Database
from app.metrics import compute_metrics
from app.tms_client import RateLimiter, TmsClient
from app.understand import understand
from tests.fake_tms import FakeTms

CONTEXT = {"reason_code": "CUSTOMER_NOT_REACHABLE", "state": "open", "pending_kind": None}
GOOD = '{"intent": "reattempt", "day_offset": 1, "weekday": null, "day_of_month": null, "slot": "evening"}'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def api_answer(text):
    """Build an API answer with a thinking block before the text block."""
    blocks = [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": text}]
    return {"content": blocks, "usage": {"input_tokens": 300, "output_tokens": 10}}


def llm_result(intent, day_offset=None, slot=None):
    """Build what classify returns."""
    return {"intent": intent, "day_offset": day_offset, "weekday": None, "day_of_month": None, "slot": slot,
            "input_tokens": 100, "output_tokens": 20}


class LlmModuleTest(unittest.TestCase):
    """The request, the parsing and the failures."""

    def test_request_has_no_sampling_or_thinking_fields(self):
        """Only the documented fields are sent, with low effort."""
        body = llm.build_request("hello [NAME]", CONTEXT)
        self.assertEqual(set(body), {"model", "max_tokens", "system", "messages", "output_config"})
        self.assertEqual(body["output_config"], {"effort": "low"})

    def test_request_holds_the_masked_text_and_the_context_only(self):
        """Nothing else about the customer goes out."""
        body = llm.build_request("hello [NAME]", dict(CONTEXT, customer_name="Asha"))
        sent = json.loads(body["messages"][0]["content"])
        self.assertEqual(sent, dict(CONTEXT, message="hello [NAME]"))

    def test_parse_plain_json(self):
        """The values and the token counts come back."""
        parsed = llm.parse_answer(api_answer(GOOD))
        self.assertEqual((parsed["intent"], parsed["day_offset"], parsed["slot"]), ("reattempt", 1, "evening"))
        self.assertEqual((parsed["input_tokens"], parsed["output_tokens"]), (300, 10))

    def test_parse_fenced_json(self):
        """A code fence around the object is accepted."""
        self.assertEqual(llm.parse_answer(api_answer("```json\n" + GOOD + "\n```"))["slot"], "evening")

    def test_parse_bad_json(self):
        """Prose and lists are refused."""
        for text in ("tomorrow I think", "[1]", ""):
            self.assertIsNone(llm.parse_answer(api_answer(text)))

    def test_parse_bad_intent(self):
        """The LLM cannot invent an intent, and address is not offered to it."""
        self.assertIsNone(llm.parse_answer(api_answer('{"intent": "address"}')))

    def test_parse_out_of_range_values(self):
        """Each value is checked."""
        for name, value in (("day_offset", 4), ("weekday", 7), ("day_of_month", 0), ("slot", "night"),
                            ("day_offset", True), ("weekday", "1")):
            text = json.dumps({"intent": "reattempt", name: value})
            self.assertIsNone(llm.parse_answer(api_answer(text)), text)

    def test_cost(self):
        """Tokens times price."""
        self.assertAlmostEqual(llm.cost_usd(1000000, 1000000), 0.60)

    def test_classify_success(self):
        """The key and the version go in the headers."""
        calls = []

        def post(url, headers, body, timeout_seconds):
            """Record the call and answer well."""
            calls.append((url, headers))
            return 200, api_answer(GOOD)

        self.assertEqual(llm.make_classifier("key", post=post)("x", CONTEXT)["intent"], "reattempt")
        self.assertEqual(calls[0][0], llm.API_URL)
        self.assertEqual(calls[0][1]["x-api-key"], "key")

    def test_classify_status_500(self):
        """A server error gives None and one warning without the text."""
        classify = llm.make_classifier("secret-key", post=lambda *arguments: (500, None))
        with self.assertLogs("llm", level="WARNING") as logs:
            self.assertIsNone(classify("secret text", CONTEXT))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("500", logs.output[0])
        self.assertNotIn("secret", logs.output[0])

    def test_classify_exception(self):
        """A network failure is not raised."""
        def post(*arguments):
            """Fail like a dead network."""
            raise OSError("down")

        with self.assertLogs("llm", level="WARNING") as logs:
            self.assertIsNone(llm.make_classifier("key", post=post)("x", CONTEXT))
        self.assertIn("OSError", logs.output[0])


class ConflictTest(unittest.TestCase):
    """When the rules disagree with themselves."""

    def test_negated_cancel_is_a_conflict(self):
        """The rules never read it as a return."""
        found = understand("do not cancel, come tomorrow evening")
        self.assertEqual((found["conflict"], found["intent"]), (True, "reattempt"))
        self.assertTrue(understand("रद्द मत करो")["conflict"])

    def test_one_group_is_no_conflict(self):
        """A plain wish is not a conflict."""
        self.assertFalse(understand("Please come tomorrow evening")["conflict"])
        self.assertTrue(understand("UPI se dunga, kal aana")["conflict"])


class AgentWithLlmTest(unittest.TestCase):
    """The agent with a scripted classifier."""

    def setUp(self):
        """Wire an agent to a fake TMS on a Monday."""
        event = {
            "ndr_id": "N1", "awb": "AWB1", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
            "attempted_at": "2026-12-21T03:00:00.000Z", "payment_mode": "COD", "cod_amount": 499,
            "customer": {"name": "Asha Kumar", "phone": "9811111111", "preferred_language": "en"},
            "address": {"line1": "17, Old Temple Road", "city": "Pune", "pincode": "400021"},
            "items": [{"sku": "S", "name": "Kurta", "qty": 1}],
        }
        address_event = dict(event, ndr_id="N2", awb="AWB2", reason_code="ADDRESS_ISSUE",
                             customer=dict(event["customer"], phone="9822222222"))
        self.tms = FakeTms([event, address_event], today=lambda: datetime.date(2026, 12, 21))
        base_url = self.tms.start()
        self.addCleanup(self.tms.stop)
        limiter = RateLimiter(limit=100000, reserve=0)
        self.calls = []
        self.answer = None
        self.agent = Agent(Database("sqlite:///:memory:"), lambda key: TmsClient(
            key, base_url=base_url, limiter=limiter, sleep=lambda seconds: None),
            now=lambda: datetime.datetime(2026, 12, 21, 3, 30, tzinfo=datetime.timezone.utc), classify=self.classify)
        self.conversation_id = self.agent.start("AWB1", "test-key")["conversation_id"]

    def classify(self, masked_text, context):
        """Record the call and give the scripted answer."""
        self.calls.append((masked_text, context))
        return self.answer

    def say(self, text):
        """Send one message."""
        return self.agent.receive(self.conversation_id, text)["messages"]

    def state(self):
        """Return the state of the conversation."""
        return self.agent.conversation(self.conversation_id)["state"]

    def test_masked_text_has_no_name_or_phone(self):
        """Personal data is hidden before the call."""
        self.say("Asha Kumar here, ring 9811111111")
        masked, context = self.calls[0]
        for secret in ("Asha", "Kumar", "9811111111"):
            self.assertNotIn(secret, masked)
        self.assertEqual(context, CONTEXT)

    def test_llm_intent_is_used_and_still_needs_a_yes(self):
        """The booking happens only after the yes."""
        self.answer = llm_result("reattempt", 1, "evening")
        self.say("someone will be home after office")
        self.assertIsNone(self.tms.shipment("AWB1")["next_attempt"])
        self.say("yes")
        self.assertEqual(self.tms.shipment("AWB1")["next_attempt"], {"date": "2026-12-22", "slot": "evening"})
        self.assertEqual(len(self.calls), 1)

    def test_none_falls_back_to_the_rules(self):
        """A conflict without an LLM answer is read by the rules."""
        self.say("do not cancel, come tomorrow evening")
        self.assertEqual(self.agent.conversation(self.conversation_id)["pending"]["kind"], "reattempt")

    def test_address_message_never_reaches_the_llm(self):
        """Neither an address nor a pincode is sent."""
        self.say("12 MG Road, do not cancel, sector 4 colony")
        self.say("my code is 56003")
        self.assertEqual(self.calls, [])

    def test_message_during_an_address_draft_never_reaches_the_llm(self):
        """The draft blocks the call."""
        self.say("12 MG Road, 560038")
        self.say("the tall white building")
        self.say("what now")
        self.assertEqual(self.calls, [])

    def test_loose_address_and_phone_parts_never_reach_the_llm(self):
        """Addresses without a pincode and phones written in groups stay here, also when we are silent."""
        messages = (
            "302 Shanti Niwas, MG Marg", "B-12 Rose Villa, Andheri West", "I live at 14 Gandhi Marg behind Ganesh temple",
            "pin 560 038", "call me on 987 654 3210", "my number is 9876 543 210",
            "14 Gandhi Marg behind the big temple, call 98-76-54-32-10", "Shanti Niwas, behind the school",
            "गांधी मार्ग, मंदिर के पीछे", "காந்தி தெரு, கோவில் அருகில்", "come to 2nd Cross", "it is 4521",
        )
        for text in messages:
            self.say(text)
        self.agent.take_over(self.conversation_id)
        for text in messages:
            self.say(text)
        self.assertEqual(self.calls, [])

    def test_times_and_dates_may_reach_the_llm(self):
        """A number that only says when to come does not block the call."""
        for text in ("after 5:30 pm maybe", "6 baje ke baad", "not before the 26th", "Dec 28 perhaps",
                     "do not cancel, deliver tomorrow between 4 and 6", "do not cancel, come after 6",
                     "don't cancel, I am back in 2 days", "someone will be home after 5", "between 4 and 6 pm please",
                     "3 ghante mein aana"):
            self.assertFalse(llm.may_hold_address_or_phone(text), text)

    def test_a_number_that_may_be_a_house_or_phone_still_blocks(self):
        """A word of time in front of a number is not enough."""
        for text in ("by 14 Rose Villa", "around 14, Rose Villa", "after 6/2", "after 12b", "before 98 76 54",
                     "between 4 and 600"):
            self.assertTrue(llm.may_hold_address_or_phone(text), text)

    def test_address_issue_chat_never_reaches_the_llm(self):
        """The answer to the opener is an address, also without any word we could list."""
        conversation_id = self.agent.start("AWB2", "test-key")["conversation_id"]
        for text in ("Rose Residency, Andheri West", "Rose Residency wing B, Andheri East",
                     "Prestige Heights, Whitefield, Bengaluru", "Shiv Mandir ke bagal mein, Andheri",
                     "शिव मंदिर के बगल में, अंधेरी", "it is the tall white building beyond the hospital"):
            self.agent.receive(conversation_id, text)
        self.assertEqual(self.calls, [])

    def test_llm_yes_does_not_confirm_a_conflicting_message(self):
        """A return is not confirmed by a message that says not to cancel."""
        self.say("Cancel it.")
        self.answer = llm_result("yes")
        self.say("do not cancel")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.state(), "open")
        self.say("ok")
        self.assertNotEqual(self.tms.shipment("AWB1")["status"], "RTO_CONFIRMED")

    def test_llm_unclear_on_a_conflict_drops_the_pending_return(self):
        """A later ok has nothing left to confirm."""
        self.say("Cancel it.")
        self.answer = llm_result("unclear")
        self.say("do not cancel")
        self.say("thanks")
        self.say("ok")
        self.assertNotEqual(self.tms.shipment("AWB1")["status"], "RTO_CONFIRMED")
        self.assertIsNone(self.agent.conversation(self.conversation_id)["pending"])

    def test_llm_yes_with_a_new_day_asks_again(self):
        """The changed day and slot are proposed, not dropped."""
        self.say("tomorrow evening")
        self.answer = llm_result("yes", 2, "morning")
        self.say("fine but the one following, early hours")
        self.assertIsNone(self.tms.shipment("AWB1")["next_attempt"])
        pending = self.agent.conversation(self.conversation_id)["pending"]
        self.assertEqual((pending["date"], pending["slot"]), ("2026-12-23", "morning"))

    def test_opt_out_found_by_the_llm_in_a_silent_state(self):
        """A STOP in other words counts also after the desk took over."""
        self.agent.take_over(self.conversation_id)
        self.answer = llm_result("opt_out")
        self.assertEqual(self.say("leave me alone"), [])
        self.assertTrue(self.tms.shipment("AWB1")["opted_out"])

    def test_stop_maybe_that_the_llm_calls_a_stop(self):
        """The second opinion opts the customer out."""
        self.answer = llm_result("opt_out")
        self.say("Too many messages, stop")
        self.assertTrue(self.tms.shipment("AWB1")["opted_out"])

    def test_stop_maybe_that_the_llm_calls_a_reattempt(self):
        """The rules still own the day and the slot."""
        self.answer = llm_result("reattempt", 3, "morning")
        self.say("phone band tha, kal shaam whatsapp karna")
        self.assertEqual(self.pending(), ("2026-12-22", "evening"))
        self.assertFalse(self.tms.shipment("AWB1")["opted_out"])

    def test_stop_maybe_is_not_confirmed_by_the_llm(self):
        """A yes, a no or unclear of the model gives the hint and leaves the return waiting."""
        self.say("Cancel it.")
        for intent in ("yes", "no", "unclear"):
            self.answer = llm_result(intent)
            self.assertIn("STOP", self.say("I don't want your messages")[0]["text"])
            pending = self.agent.conversation(self.conversation_id)["pending"]
            self.assertEqual(pending, {"kind": "rto", "confirm_open": False})
        self.assertNotEqual(self.tms.shipment("AWB1")["status"], "RTO_CONFIRMED")

    def pending(self):
        """Return the proposed date and slot."""
        pending = self.agent.conversation(self.conversation_id)["pending"]
        return pending["date"], pending["slot"]

    def test_llm_fills_only_the_missing_slot(self):
        """One call, and the day of the rules stays."""
        self.answer = llm_result("reattempt", 3, "morning")
        self.say("come tomorrow after office hours")
        self.assertEqual((self.pending(), len(self.calls)), (("2026-12-22", "morning"), 1))

    def test_another_answer_does_not_overrule_a_reattempt(self):
        """The default slot is used."""
        self.answer = llm_result("rto")
        self.say("tomorrow")
        self.assertEqual(self.pending(), ("2026-12-22", "evening"))

    def test_rules_own_the_time_of_a_conflicting_message(self):
        """The LLM names the wish, the rules name the day."""
        self.answer = llm_result("reattempt", 2, "morning")
        self.say("do not cancel, come tomorrow evening")
        self.assertEqual(self.pending(), ("2026-12-22", "evening"))

    def test_llm_yes_never_confirms_a_question_or_laughter(self):
        """Nothing is written."""
        self.say("cancel it")
        self.answer = llm_result("yes")
        self.say("you sure about that?")
        self.say("ha ha")
        self.assertNotEqual(self.tms.shipment("AWB1")["status"], "RTO_CONFIRMED")

    def test_prompt_explains_clock_times(self):
        """The slot limits and the after-work words are in the prompt."""
        for words in ("17:00", "12:00", "after office", "at night"):
            self.assertIn(words, llm.SYSTEM_PROMPT)

    def test_calls_are_stored_and_counted(self):
        """Failed calls are rows too, and the cost is summed."""
        self.say("hmm")
        self.answer = llm_result("unclear")
        self.say("hmm")
        rows = self.agent.database.query("SELECT intent, input_tokens FROM llm_calls ORDER BY input_tokens")
        self.assertEqual(rows, [{"intent": "failed", "input_tokens": 0}, {"intent": "unclear", "input_tokens": 100}])
        metrics = compute_metrics(self.agent.database)
        self.assertEqual((metrics["llm_calls"], metrics["llm_cost_usd"]), (2, 0.00002))
        self.assertIsNone(metrics["cost_inr_per_rescued"])

    def test_cost_per_rescued_shipment(self):
        """Cost times rate over rescued."""
        self.answer = llm_result("reattempt", 1, "evening")
        self.say("after office please")
        self.say("yes")
        self.assertEqual(compute_metrics(self.agent.database, usd_inr=100.0)["cost_inr_per_rescued"], 0.002)


class EvalScriptTest(unittest.TestCase):
    """eval/run_eval.py on a small pack."""

    def run_pack(self, gold_action):
        """Write a pack of one conversation and run the script on it."""
        specification = importlib.util.spec_from_file_location("run_eval", os.path.join(ROOT, "eval", "run_eval.py"))
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        sample = {"conversation_id": "C1", "reason_code": "CUSTOMER_REFUSED", "language": "en", "city": "Pune",
                  "brand": "Plum", "customer_turns": ["Cancel it.", "Yes"], "gold": {"action": gold_action}}
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "sample_conversations.jsonl"), "w", encoding="utf-8") as file:
                file.write(json.dumps(sample) + "\n")
            with contextlib.redirect_stdout(output):
                code = module.main(["--pack", folder])
        return code, output.getvalue().splitlines()

    def test_right_outcome(self):
        """Exit code 0 and the cost lines."""
        code, lines = self.run_pack("rto")
        self.assertEqual((code, lines[-1]), (0, "overall: 100.0%"))
        self.assertIn("LLM calls: 0", lines)
        self.assertEqual(lines[-2], "LLM calls failed: 0")
        self.assertIn("cost per rescued shipment: n/a", lines)

    def test_wrong_outcome(self):
        """A miss gives exit code 1."""
        code, lines = self.run_pack("prepaid")
        self.assertEqual((code, lines[-1]), (1, "overall: 0.0%"))


if __name__ == "__main__":
    unittest.main()
