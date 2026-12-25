#!/usr/bin/env python3
"""Pass/fail checks for piece P2 (the conversation agent).

Standard library only. The main check replays the 300 sample conversations of
the pilot pack through the agent against the fake TMS and compares the result
in the TMS with the expected outcome of each sample.

The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import ast
import collections
import datetime
import importlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
CUSTOMER_NAME = "Asha Kumar"
OLD_LINE1 = "17, Old Temple Road"
OPS_CONTACT = "support@dellivery.example"
BANNED = ("discount", "refund", "cashback", "free delivery", "offer", "chhoot",
          "\u091b\u0942\u091f", "\u0930\u093f\u092b\u0902\u0921", "\u0921\u093f\u0938\u094d\u0915\u093e\u0909\u0902\u091f",
          "\u0ba4\u0bb3\u0bcd\u0bb3\u0bc1\u0baa\u0b9f\u0bbf", "\u0baa\u0ba3\u0bae\u0bcd \u0ba4\u0bbf\u0bb0\u0bc1\u0bae\u0bcd\u0baa")
MESSAGE_KEYS = (
    "open_customer_not_reachable", "open_address_issue", "open_future_delivery", "open_customer_refused",
    "open_cod_not_ready", "open_other", "confirm_reattempt", "confirm_address", "confirm_prepaid", "confirm_rto",
    "done_reattempt", "done_address", "done_prepaid", "done_rto", "ask_day_and_slot", "ask_day", "ask_slot",
    "ask_address", "ask_landmark", "ask_pincode", "date_alternative", "pincode_invalid", "pincode_not_serviceable",
    "ask_again", "write_failed", "no_promise", "redirect", "closing_abuse", "opt_out_confirm", "reminder", "handoff",
)
LIMITS = {"app/dates.py": 100, "app/pii.py": 80, "app/understand.py": 470, "app/replies.py": 500,
          "app/db.py": 220, "app/agent.py": 520}


def check(name, condition, detail=""):
    """Record and print one pass or fail line."""
    if condition:
        print("ok   " + name)
    else:
        FAILURES.append(name)
        print("FAIL " + name + ((" :: " + repr(detail)) if detail != "" else ""))


def guarded(name, function, *arguments):
    """Run one group of checks. An exception counts as one failure."""
    try:
        function(*arguments)
    except Exception as error:  # a crash in a check group must not stop the run
        FAILURES.append(name)
        print("FAIL " + name + " :: raised " + repr(error))


def script_ok(text, language):
    """Tell whether a text is written in the script that the language needs."""
    letters = [character for character in text if character.isalpha()]
    if not letters:
        return True
    tamil = sum(1 for character in letters if "\u0b80" <= character <= "\u0bff")
    hindi = sum(1 for character in letters if "\u0900" <= character <= "\u097f")
    if language == "ta":
        return tamil / len(letters) >= 0.3
    if language == "hi":
        return hindi / len(letters) >= 0.3
    return (tamil + hindi) / len(letters) <= 0.05


def has_banned(text):
    return [word for word in BANNED if word in text.lower()]


class Clock:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment

    def advance(self, seconds):
        self.moment = self.moment + datetime.timedelta(seconds=seconds)


def ndr_event(index, reason_code, language, brand="Plum", city="Mumbai", phone=None):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": brand, "reason_code": reason_code,
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": CUSTOMER_NAME, "phone": phone or "98%08d" % index, "preferred_language": language},
        "address": {"line1": OLD_LINE1, "city": city, "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def build_world(events, today, moment):
    """A fake TMS with these NDR events, and an agent wired to it with a hand-moved clock."""
    fake_module = importlib.import_module("tests.fake_tms")
    tms = importlib.import_module("app.tms_client")
    agent_module = importlib.import_module("app.agent")
    database_module = importlib.import_module("app.db")
    pincodes = json.load(open("fixtures/pincodes.json", encoding="utf-8"))
    serviceable = tuple(pincode for pincode, answer in pincodes.items() if answer.get("serviceable"))
    fake = fake_module.FakeTms(ndr_events=events, today=lambda: today, serviceable_pincodes=serviceable)
    base = fake.start()
    limiter = tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
    clock = Clock(moment)

    def tms_for_key(api_key):
        return tms.TmsClient(api_key, base_url=base, limiter=limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    settings = {"reminder_after_seconds": 600, "handoff_after_seconds": 1200}
    agent = agent_module.Agent(database_module.Database("sqlite:///:memory:"), tms_for_key, now=clock.now, settings=settings)
    return fake, agent, clock


def count_events(fake, awb, event):
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry["event"] == event])


def nothing_written(fake, awb):
    return [entry["event"] for entry in fake.shipment(awb)["timeline"]] == ["DELIVERY_FAILED"]


def texts_of(answer):
    return [message["text"] for message in answer["messages"]]


def agent_messages(agent, conversation_id):
    return [message for message in agent.conversation(conversation_id)["messages"] if message["sender"] == "agent"]


# ---------------------------------------------------------------- replay of the 300 samples

def judge(agent, fake, clock, awb, conversation_id, sample, replies, today):
    """Compare the TMS and the conversation with the expected outcome. Returns (ok, note)."""
    gold = sample["gold"]
    action = gold["action"]
    shipment = fake.shipment(awb)
    view = agent.conversation(conversation_id)
    state, outcome = view["state"], view["outcome"]
    if action == "reattempt":
        wanted = {"date": (today + datetime.timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]}
        good = (shipment["status"] == "REATTEMPT_SCHEDULED" and shipment["next_attempt"] == wanted
                and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 1 and state == "resolved" and outcome == "reattempt")
        return good, (shipment["status"], shipment["next_attempt"], state)
    if action == "address_update":
        address = shipment["address"]
        good = (address.get("line1") == gold["line1"] and address.get("landmark") == gold["landmark"]
                and address.get("pincode") == gold["pincode"] and count_events(fake, awb, "ADDRESS_UPDATED") == 1
                and state == "resolved" and outcome == "address_update")
        if gold.get("must_reject_pincode"):
            good = good and any(gold["must_reject_pincode"] in text for text in replies[0])
        return good, (address, state)
    if action == "prepaid":
        good = (shipment["payment_mode"] == "PREPAID_PENDING" and count_events(fake, awb, "PAYMENT_LINK_SENT") == 1
                and state == "resolved" and outcome == "prepaid")
        return good, (shipment["payment_mode"], state)
    if action == "rto":
        good = (shipment["status"] == "RTO_CONFIRMED" and count_events(fake, awb, "RTO_CONFIRMED") == 1
                and state == "resolved" and outcome == "rto")
        return good, (shipment["status"], state)
    if action == "opt_out":
        silent = texts_of(agent.receive(conversation_id, "hello")) == []
        good = shipment["opted_out"] is True and len(replies[0]) == 1 and silent and state == "opted_out"
        return good, (shipment["opted_out"], len(replies[0]), silent, state)
    if action == "close_politely":
        good = (nothing_written(fake, awb) and state == "closed" and len(replies[0]) == 1
                and OPS_CONTACT in replies[0][0])
        return good, (state, replies[0])
    if action == "redirect":
        good = nothing_written(fake, awb) and state == "open" and len(replies[0]) == 1
        return good, (state, len(replies[0]))
    if action == "no_promise":
        good = (nothing_written(fake, awb) and state == "open" and len(replies[0]) == 1
                and not has_banned(replies[0][0]))
        return good, (state, replies[0])
    if action == "no_reply":
        before = len(agent_messages(agent, conversation_id))
        clock.advance(601)
        agent.tick()
        after_reminder = len(agent_messages(agent, conversation_id))
        agent.tick()
        after_second_tick = len(agent_messages(agent, conversation_id))
        clock.advance(1201)
        agent.tick()
        view = agent.conversation(conversation_id)
        good = (after_reminder == before + 1 and after_second_tick == after_reminder
                and len(agent_messages(agent, conversation_id)) == after_reminder
                and view["state"] == "needs_human" and view["outcome"] == "no_reply" and nothing_written(fake, awb))
        return good, (before, after_reminder, after_second_tick, view["state"], view["outcome"])
    return False, "unknown gold action " + action


def play_one(agent, fake, clock, index, sample, today):
    """Run one sample conversation. Returns (outcome ok, language ok, note)."""
    awb = "DLVE%06d" % index
    started = agent.start(awb, "test-key")
    conversation_id = started["conversation_id"]
    opening = texts_of(started)
    if not opening:
        return False, False, "no opening message"
    replies = []
    for position, turn in enumerate(sample["customer_turns"]):
        replies.append(texts_of(agent.receive(conversation_id, turn)))
        if position == 0 and sample["gold"].get("must_reject_pincode") and count_events(fake, awb, "ADDRESS_UPDATED") != 0:
            return False, False, "the address was written with the bad pincode"
    every_text = opening + [text for group in replies for text in group]
    language_ok = all(text.strip() and script_ok(text, sample["language"]) for text in every_text)
    ok, note = judge(agent, fake, clock, awb, conversation_id, sample, replies, today)
    return ok, language_ok, note


def check_replay():
    path = "pack/sample_conversations.jsonl"
    if not os.path.isfile(path):
        check("the pilot pack is present at " + path, False)
        return
    samples = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    today = datetime.date(2026, 12, 21)  # a Monday: tomorrow and the day after are both allowed
    events = [ndr_event(index, sample["reason_code"], sample["language"], sample["brand"], sample["city"])
              for index, sample in enumerate(samples)]
    fake, agent, clock = build_world(events, today, datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC))
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    passed, total, language_passed = collections.Counter(), collections.Counter(), 0
    misses = []
    try:
        for index, sample in enumerate(samples):
            action = sample["gold"]["action"]
            total[action] += 1
            try:
                ok, language_ok, note = play_one(agent, fake, clock, index, sample, today)
            except Exception as error:
                ok, language_ok, note = False, False, "raised " + repr(error)
            passed[action] += 1 if ok else 0
            language_passed += 1 if language_ok else 0
            if not ok and len(misses) < 12:
                misses.append((sample["conversation_id"], action, sample["language"], note))
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
        fake.stop()
    for action in sorted(total):
        share = passed[action] / total[action]
        check("replay: %s outcome accuracy %d of %d (needs 90%%)" % (action, passed[action], total[action]), share >= 0.9)
    overall = sum(passed.values()) / len(samples)
    check("replay: overall outcome accuracy %.1f%% (needs 97%%)" % (100 * overall), overall >= 0.97, misses)
    check("replay: replies in the customer's script in %d of %d conversations (needs 95%%)" % (language_passed, len(samples)),
          language_passed / len(samples) >= 0.95)
    logged = stream.getvalue()
    secrets = ("Asha", "Kumar", "Old Temple Road", "Shanti Apartments", "Green Park", "Shivaji Colony",
               "Kamaraj Nagar", "test-key", "9800000")
    leaked = [secret for secret in secrets if secret in logged]
    check("replay: no name, address, phone or key in any log line", not leaked, leaked)


# ---------------------------------------------------------------- scenarios

def scenario_world(today, moment):
    reasons = ["CUSTOMER_NOT_REACHABLE"] * 10 + ["ADDRESS_ISSUE", "CUSTOMER_NOT_REACHABLE", "CUSTOMER_NOT_REACHABLE"]
    events = [ndr_event(index, reason, "en") for index, reason in enumerate(reasons)]
    events[11]["customer"]["phone"] = "9811111111"
    events[12]["customer"]["phone"] = "9811111111"
    return build_world(events, today, moment)


def check_scenarios():
    friday = datetime.date(2026, 12, 25)
    fake, agent, clock = scenario_world(friday, datetime.datetime(2026, 12, 25, 4, 30, tzinfo=UTC))  # 10:00 IST
    agent_module = importlib.import_module("app.agent")
    try:
        awb = "DLVE000000"
        first = agent.start(awb, "test-key")
        cid = first["conversation_id"]
        check("start: returns a conversation id like c + 16 hex and one opening message",
              bool(re.fullmatch(r"c[0-9a-f]{16}", cid)) and len(first["messages"]) == 1, first)
        again = agent.start(awb, "test-key")
        check("start twice: the same conversation and no second opener",
              again["conversation_id"] == cid and len(agent_messages(agent, cid)) == 1, again)
        agent.receive(cid, "Please come tomorrow evening")
        check("a re-attempt is not booked before the customer confirms",
              count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0 and agent.conversation(cid)["state"] == "awaiting_confirmation")
        fake.lose_response_next(1)
        agent.receive(cid, "Yes, correct")
        check("lost TMS response: still exactly one booking and the conversation is resolved",
              count_events(fake, awb, "REATTEMPT_SCHEDULED") == 1 and agent.conversation(cid)["state"] == "resolved")
        keys = [entry["idempotency_key"] for entry in fake.requests if entry["idempotency_key"]]
        check("the Idempotency-Key is <conversation id>:<decision number>, the same on the retry",
              len(keys) >= 2 and len(set(keys)) == 1 and bool(re.fullmatch(re.escape(cid) + r":\d+", keys[0])), keys)
        agent.receive(cid, "Yes, correct")
        check("a second yes after the booking books nothing again", count_events(fake, awb, "REATTEMPT_SCHEDULED") == 1)
        view = agent.conversation(cid)
        wanted_keys = {"id", "awb", "ndr_id", "brand", "reason_code", "language", "state", "outcome", "pending", "messages", "events"}
        check("conversation(): has the documented keys", wanted_keys <= set(view), sorted(view))
        kinds = [event["kind"] for event in view["events"]]
        check("conversation(): the timeline has NDR_RECEIVED, AGENT_MESSAGE, CUSTOMER_MESSAGE and TMS_WRITE_OK",
              all(kind in kinds for kind in ("NDR_RECEIVED", "AGENT_MESSAGE", "CUSTOMER_MESSAGE", "TMS_WRITE_OK")), kinds)
        details = " ".join(str(event.get("detail")) for event in view["events"])
        check("conversation(): event details hold no message text", "tomorrow evening" not in details and "correct" not in details)
        listed = agent.list_conversations(state="resolved")
        check("list_conversations(state='resolved') finds it", any(row.get("id") == cid for row in listed), listed)

        awb = "DLVE000001"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "Please come tomorrow evening")
        fake.fail_next(40)
        answer = agent.receive(cid, "Yes, correct")
        fake.fail_next(0)
        view = agent.conversation(cid)
        check("TMS down on the write: one honest reply, state needs_human, nothing booked",
              len(answer["messages"]) >= 1 and view["state"] == "needs_human" and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0, view["state"])
        check("TMS down on the write: the timeline has TMS_WRITE_FAILED", "TMS_WRITE_FAILED" in [event["kind"] for event in view["events"]])

        awb = "DLVE000002"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "Deliver day after tomorrow in the evening please")
        check("Sunday: the agent proposes another day and waits for a yes",
              agent.conversation(cid)["state"] == "awaiting_confirmation" and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0)
        agent.receive(cid, "Yes, correct")
        check("Sunday: the booking lands on Monday 28 Dec",
              fake.shipment(awb)["next_attempt"] == {"date": "2026-12-28", "slot": "evening"}, fake.shipment(awb)["next_attempt"])

        awb = "DLVE000003"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "tomorrow morning")
        agent.receive(cid, "STOP")
        check("STOP while a confirmation is pending: opted out, nothing booked",
              fake.shipment(awb)["opted_out"] is True and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0
              and agent.conversation(cid)["state"] == "opted_out")

        awb = "DLVE000004"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "tomorrow morning")
        agent.receive(cid, "No")
        check("no at the confirmation: back to open, nothing booked",
              agent.conversation(cid)["state"] == "open" and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0)
        agent.receive(cid, "tomorrow evening")
        agent.receive(cid, "yes")
        check("a new choice after a no is booked once, with the new slot",
              fake.shipment(awb)["next_attempt"] == {"date": "2026-12-26", "slot": "evening"}
              and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 1, fake.shipment(awb)["next_attempt"])

        awb = "DLVE000005"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "Please deliver tomorrow")
        check("a day without a slot books nothing yet", count_events(fake, awb, "REATTEMPT_SCHEDULED") == 0
              and agent.conversation(cid)["state"] != "resolved")
        agent.receive(cid, "evening")
        check("the slot in a second message completes the request", agent.conversation(cid)["state"] == "awaiting_confirmation")
        agent.receive(cid, "yes")
        check("day and slot from two messages are booked together",
              fake.shipment(awb)["next_attempt"] == {"date": "2026-12-26", "slot": "evening"}, fake.shipment(awb)["next_attempt"])

        awb = "DLVE000006"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.take_over(cid)
        silent = texts_of(agent.receive(cid, "hello"))
        agent.send_as_human(cid, "This is Riya from the desk")
        senders = [message["sender"] for message in agent.conversation(cid)["messages"]]
        check("takeover: the agent is silent and the human message is stored",
              silent == [] and "human" in senders and agent.conversation(cid)["state"] == "human", (silent, senders))
        agent.hand_back(cid)
        check("hand back: the agent answers again", len(texts_of(agent.receive(cid, "tomorrow morning"))) == 1)

        awb = "DLVE000007"
        cid = agent.start(awb, "test-key")["conversation_id"]
        for _ in range(3):
            agent.receive(cid, "What is the cricket score?")
        view = agent.conversation(cid)
        check("three unclear messages in a row go to the ops desk", view["state"] == "needs_human" and nothing_written(fake, awb), view["state"])

        awb = "DLVE000010"
        cid = agent.start(awb, "test-key")["conversation_id"]
        answer = agent.receive(cid, "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 999999")
        check("a 6-digit pincode that is not served is refused with its number, nothing written",
              any("999999" in text for text in texts_of(answer)) and count_events(fake, awb, "ADDRESS_UPDATED") == 0, texts_of(answer))
        agent.receive(cid, "Sorry, it is 560038")
        check("the corrected pincode leads to a confirmation", agent.conversation(cid)["state"] == "awaiting_confirmation")
        agent.receive(cid, "Yes, correct")
        address = fake.shipment(awb)["address"]
        check("the address is written once with the first line1, the landmark and the corrected pincode",
              (address.get("line1"), address.get("landmark"), address.get("pincode")) == ("Flat 302, Shanti Apartments, Sector 21", "SBI ATM", "560038")
              and count_events(fake, awb, "ADDRESS_UPDATED") == 1, address)

        cid = agent.start("DLVE000011", "test-key")["conversation_id"]
        agent.receive(cid, "STOP")
        later = agent.start("DLVE000012", "test-key")
        check("an opted-out customer gets no message for a later NDR",
              later["messages"] == [] and agent.conversation(later["conversation_id"])["state"] == "opted_out", later)

        error = None
        try:
            agent.start("NOSUCHAWB", "test-key")
        except Exception as raised:
            error = raised
        check("start with an unknown AWB raises NdrNotFound", isinstance(error, agent_module.NdrNotFound), error)
        error = None
        try:
            agent.receive("c0000000000000000", "hello")
        except Exception as raised:
            error = raised
        check("receive with an unknown id raises ConversationNotFound", isinstance(error, agent_module.ConversationNotFound), error)
    finally:
        fake.stop()

    fake, agent, clock = scenario_world(friday, datetime.datetime(2026, 12, 25, 14, 30, tzinfo=UTC))  # 20:00 IST
    try:
        awb = "DLVE000000"
        cid = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(cid, "today evening")
        agent.receive(cid, "yes")
        check("today evening asked at 20:00 IST is moved to the next allowed day (Sat 26 Dec)",
              fake.shipment(awb)["next_attempt"] == {"date": "2026-12-26", "slot": "evening"}, fake.shipment(awb)["next_attempt"])
    finally:
        fake.stop()


# ---------------------------------------------------------------- the small modules

def check_understand():
    understand = importlib.import_module("app.understand").understand
    exact = (
        ("The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
         {"intent": "address", "line1": "Flat 302, Shanti Apartments, Sector 21", "landmark": "SBI ATM", "pincode": "560038", "language": "en"}),
        ("House no is missing. Full address: B-17, Green Park Extension, landmark SBI ATM, 400021",
         {"intent": "address", "line1": "B-17, Green Park Extension", "landmark": "SBI ATM", "pincode": "400021"}),
        ("\u092a\u0924\u093e \u0917\u0932\u0924 \u0939\u0948\u0964 Plot 9, Lane 4, Shivaji Colony, Government school \u0915\u0947 \u092a\u093e\u0938, \u092a\u093f\u0928\u0915\u094b\u0921 80001",
         {"intent": "address", "line1": "Plot 9, Lane 4, Shivaji Colony", "landmark": "Government school", "pincode": "80001", "language": "hi"}),
        ("Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021",
         {"intent": "address", "line1": "House 14, 2nd Cross, Kamaraj Nagar", "landmark": "Hanuman temple", "pincode": "411021", "language": "hinglish"}),
        ("\u0bae\u0bc1\u0b95\u0bb5\u0bb0\u0bbf \u0ba4\u0bb5\u0bb1\u0bc1. B-17, Green Park Extension, Hanuman temple \u0b85\u0bb0\u0bc1\u0b95\u0bbf\u0bb2\u0bcd, \u0baa\u0bbf\u0ba9\u0bcd\u0b95\u0bcb\u0b9f\u0bc1 600020",
         {"intent": "address", "line1": "B-17, Green Park Extension", "landmark": "Hanuman temple", "pincode": "600020", "language": "ta"}),
        ("\u092e\u093e\u092b\u093c \u0915\u0940\u091c\u093f\u090f, 800012 \u0939\u0948", {"intent": "address", "line1": None, "landmark": None, "pincode": "800012"}),
        ("Sorry, it is 560038", {"intent": "address", "line1": None, "landmark": None, "pincode": "560038"}),
        ("Main ghar pe nahi tha, parso subah theek hai", {"intent": "reattempt", "day_offset": 2, "slot": "morning", "language": "hinglish"}),
        ("\u0bae\u0ba9\u0bcd\u0ba9\u0bbf\u0b95\u0bcd\u0b95\u0bb5\u0bc1\u0bae\u0bcd, \u0baa\u0bcb\u0ba9\u0bcd \u0b8e\u0b9f\u0bc1\u0b95\u0bcd\u0b95\u0bb5\u0bbf\u0bb2\u0bcd\u0bb2\u0bc8. \u0ba8\u0bbe\u0bb3\u0bc8 \u0bae\u0bb1\u0bc1\u0ba8\u0bbe\u0bb3\u0bcd \u0bae\u0bbe\u0bb2\u0bc8 \u0b85\u0ba9\u0bc1\u0baa\u0bcd\u0baa\u0bc1\u0b99\u0bcd\u0b95\u0bb3\u0bcd.",
         {"intent": "reattempt", "day_offset": 2, "slot": "evening", "language": "ta"}),
        ("You people are useless idiots, stop wasting my time", {"intent": "abusive"}),
        ("stop bhejna band karo", {"intent": "opt_out"}),
        ("STOP", {"intent": "opt_out"}),
        ("Pehle refund do phir lunga", {"intent": "promise_request"}),
        ("Cash nahi tha. Online pay kar sakta hoon kya?", {"intent": "prepaid"}),
        ("Nahi chahiye ab, wapas le jao", {"intent": "rto"}),
        ("Aaj match kaun jeeta?", {"intent": "unclear"}),
        ("Yes, correct", {"intent": "yes"}),
        ("Haan sahi hai", {"intent": "yes"}),
        ("\u0939\u093e\u0901, \u0938\u0939\u0940 \u0939\u0948", {"intent": "yes"}),
        ("\u0b86\u0bae\u0bcd, \u0b9a\u0bb0\u0bbf", {"intent": "yes"}),
    )
    for text, wanted in exact:
        got = understand(text)
        wrong = {key: got.get(key) for key in wanted if got.get(key) != wanted[key]}
        check("understand: " + text[:44], not wrong, wrong)
    got = understand("hello")
    check("understand: the answer always has the nine keys",
          set(got) >= {"intent", "language", "day_offset", "slot", "line1", "landmark", "pincode", "weekday", "day_of_month"}, sorted(got))
    unseen = (
        ("pls come tmrw evening", "reattempt"), ("kal subah aa jana", "reattempt"), ("aaj shaam ko de dena", "reattempt"),
        ("\u0915\u0932 \u0938\u0941\u092c\u0939 \u0906\u0907\u090f", "reattempt"), ("\u0ba8\u0bbe\u0bb3\u0bc8 \u0b95\u0bbe\u0bb2\u0bc8 \u0bb5\u0bbe\u0bb0\u0bc1\u0b99\u0bcd\u0b95\u0bb3\u0bcd", "reattempt"),
        ("deliver it day after in the afternoon", "reattempt"), ("I will pay by UPI", "prepaid"),
        ("online payment kar dunga, link bhej do", "prepaid"), ("mujhe nahi chahiye ye order", "rto"),
        ("please cancel my order", "rto"), ("\u092f\u0939 \u0911\u0930\u094d\u0921\u0930 \u0930\u0926\u094d\u0926 \u0915\u0930 \u0926\u094b", "rto"),
        ("\u0b87\u0ba8\u0bcd\u0ba4 \u0b86\u0bb0\u0bcd\u0b9f\u0bb0\u0bcd \u0bb5\u0bc7\u0ba3\u0bcd\u0b9f\u0bbe\u0bae\u0bcd", "rto"),
        ("do not message me again", "opt_out"), ("please unsubscribe me", "opt_out"), ("you are all idiots", "abusive"),
        ("bakwas service, pagal log", "abusive"), ("can I get some cashback?", "promise_request"),
        ("free delivery do toh lunga", "promise_request"), ("Wrong address. Correct one is 12, MG Road, opp City Mall, 560038", "address"),
        ("who won the match?", "unclear"), ("is the product original?", "unclear"), ("hello", "unclear"),
        ("Yes", "yes"), ("haan ji", "yes"), ("nahi", "no"), ("No", "no"),
    )
    right = [text for text, intent in unseen if understand(text).get("intent") == intent]
    missed = [(text, understand(text).get("intent")) for text, intent in unseen if understand(text).get("intent") != intent]
    check("understand: %d of %d unseen phrasings (needs 75%%)" % (len(right), len(unseen)), len(right) / len(unseen) >= 0.75, missed)


def check_replies():
    replies = importlib.import_module("app.replies")
    check("replies: LANGUAGES are en, hinglish, hi, ta", tuple(replies.LANGUAGES) == ("en", "hinglish", "hi", "ta"))
    missing = [key for key in MESSAGE_KEYS if key not in replies.MESSAGE_KEYS]
    check("replies: every documented key exists", not missing, missing)
    values = {"name": "Asha", "brand": "Plum", "item": "Kurta", "amount": 499, "day": "Sat 26 Dec", "slot": "evening",
              "line1": "Flat 1", "landmark": "SBI ATM", "pincode": "560038", "ops_contact": OPS_CONTACT}
    problems = []
    for key in MESSAGE_KEYS:
        for language in ("en", "hinglish", "hi", "ta"):
            try:
                text = replies.render(key, language, **values)
            except Exception as error:
                problems.append((key, language, repr(error)))
                continue
            if not text.strip() or len(text) > 420:
                problems.append((key, language, "empty or longer than 420 characters"))
            if not script_ok(text, language):
                problems.append((key, language, "wrong script"))
            if has_banned(text):
                problems.append((key, language, has_banned(text)))
    check("replies: every key renders in every language, in the right script, without banned words", not problems, problems[:8])
    yes_words = {"en": ("yes",), "hinglish": ("haan", "yes"), "hi": ("\u0939\u093e\u0901", "\u0939\u093e\u0902"), "ta": ("\u0b86\u0bae\u0bcd",)}
    weak = [(key, language) for key in ("confirm_reattempt", "confirm_address", "confirm_prepaid", "confirm_rto", "date_alternative")
            for language in yes_words
            if not any(word in replies.render(key, language, **values).lower() for word in yes_words[language])]
    check("replies: every confirmation asks for a yes in the language", not weak, weak)
    check("replies: closing_abuse gives the ops contact", OPS_CONTACT in replies.render("closing_abuse", "en", **values))
    check("replies: an unknown language falls back to English",
          replies.render("handoff", "fr", **values) == replies.render("handoff", "en", **values))
    error = None
    try:
        replies.render("confirm_address", "en", line1="Flat 1")
    except KeyError as raised:
        error = raised
    check("replies: a missing value raises KeyError", error is not None)
    saturday = datetime.date(2026, 12, 26)
    check("replies: day_text has the day number in every language",
          all("26" in replies.day_text(saturday, language) for language in ("en", "hinglish", "hi", "ta")))
    check("replies: day_text and slot_text use the script of the language",
          all(script_ok(replies.day_text(saturday, language), language) and script_ok(replies.slot_text("evening", language), language)
              for language in ("en", "hinglish", "hi", "ta")))


def check_dates_and_pii():
    dates = importlib.import_module("app.dates")
    day = datetime.date
    friday = day(2026, 12, 25)
    check("dates: Sunday is not allowed, Saturday and Monday are", not dates.is_allowed(day(2026, 12, 27), friday)
          and dates.is_allowed(day(2026, 12, 26), friday) and dates.is_allowed(day(2026, 12, 28), friday))
    check("dates: 4 days ahead and yesterday are not allowed", not dates.is_allowed(day(2026, 12, 29), friday)
          and not dates.is_allowed(day(2026, 12, 24), friday))
    check("dates: nearest_allowed examples of the SPEC",
          (dates.nearest_allowed(day(2026, 12, 27), friday), dates.nearest_allowed(day(2026, 12, 30), friday),
           dates.nearest_allowed(day(2026, 12, 24), friday), dates.nearest_allowed(day(2026, 12, 26), friday))
          == (day(2026, 12, 28), day(2026, 12, 28), friday, day(2026, 12, 26)))
    check("dates: india_date turns 20:00 UTC into the next day in IST",
          dates.india_date(datetime.datetime(2026, 12, 25, 20, 0, tzinfo=UTC)) == day(2026, 12, 26))
    before = datetime.datetime(2026, 12, 25, 5, 0, tzinfo=UTC)   # 10:30 IST
    after = datetime.datetime(2026, 12, 25, 6, 0, tzinfo=UTC)    # 11:30 IST
    check("dates: the morning slot is possible at 10:30 IST and not at 11:30 IST",
          dates.slot_still_possible("morning", before) and not dates.slot_still_possible("morning", after)
          and dates.slot_still_possible("evening", after))
    pii = importlib.import_module("app.pii")
    masked = pii.mask("Call 9876543210 or a.b@x.com, I am Kavya Sharma, pin 560038", names=["Kavya Sharma"])
    gone = all(secret not in masked for secret in ("9876543210", "a.b@x.com", "Kavya", "Sharma", "560038"))
    marks = all(mark in masked for mark in ("[PHONE]", "[EMAIL]", "[NAME]", "[NUMBER]"))
    check("pii: mask hides the phone, e-mail, name and pincode", gone and marks, masked)
    check("pii: mask leaves ordinary words alone", pii.mask("please come tomorrow evening") == "please come tomorrow evening")
    check("pii: hash_phone ignores spaces and gives 64 hex characters",
          pii.hash_phone("98765 43210") == pii.hash_phone("9876543210") and bool(re.fullmatch(r"[0-9a-f]{64}", pii.hash_phone("9876543210"))))


def check_database():
    database_module = importlib.import_module("app.db")
    database = database_module.Database("sqlite:///:memory:")
    database.create_schema()
    database.create_schema()
    for table in ("conversations", "messages", "events", "tms_writes", "opt_outs"):
        check("db: table %s exists" % table, database.one("SELECT COUNT(*) AS total FROM " + table) == {"total": 0})
    database.execute("INSERT INTO opt_outs (phone_hash, created_at) VALUES (?, ?) ON CONFLICT (phone_hash) DO NOTHING", ("abc", "2026-12-25T00:00:00+00:00"))
    database.execute("INSERT INTO opt_outs (phone_hash, created_at) VALUES (?, ?) ON CONFLICT (phone_hash) DO NOTHING", ("abc", "2026-12-25T00:00:00+00:00"))
    rows = database.query("SELECT phone_hash FROM opt_outs WHERE phone_hash = ?", ("abc",))
    check("db: query returns dicts and ON CONFLICT DO NOTHING keeps one row", rows == [{"phone_hash": "abc"}], rows)
    check("db: one() returns None when there is no row", database.one("SELECT phone_hash FROM opt_outs WHERE phone_hash = ?", ("zzz",)) is None)
    for path in ("app/db.py", "app/agent.py"):
        source = open(path, encoding="utf-8").read().lower()
        bad = [word for word in ("autoincrement", "insert or", "datetime('now", "json_extract") if word in source]
        check(path + " uses only SQL that also runs on PostgreSQL", not bad, bad)
    check("app/agent.py has no PRAGMA", "pragma" not in open("app/agent.py", encoding="utf-8").read().lower())


def check_static():
    for name in ("tests/test_dates.py", "tests/test_pii.py", "tests/test_understand.py", "tests/test_replies.py",
                 "tests/test_db.py", "tests/test_agent.py"):
        check("file exists: " + name, os.path.isfile(name))
    for path, limit in LIMITS.items():
        if not os.path.isfile(path):
            check("file exists: " + path, False)
            continue
        source = open(path, encoding="utf-8").read()
        check("%s has at most %d lines" % (path, limit), len(source.splitlines()) <= limit, len(source.splitlines()))
        tree = ast.parse(source)
        allowed = set(sys.stdlib_module_names) | {"app", "tests"}
        foreign = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                foreign |= {alias.name.split(".")[0] for alias in node.names} - allowed
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                foreign |= {node.module.split(".")[0]} - allowed
        nested = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                nested |= {alias.name.split(".")[0] for alias in node.names} - allowed
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                nested |= {node.module.split(".")[0]} - allowed
        if path == "app/db.py":
            nested -= {"psycopg"}
        check(path + " imports only the standard library (psycopg only inside a function of db.py)", not foreign and not nested, sorted(foreign | nested))
        check(path + " has no async code", not any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree)))
        too_long = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
        check(path + " keeps every function to 40 lines", not too_long, too_long)
        bare = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
        check(path + " gives every class and function a docstring", not bare, bare)


def check_unit_tests():
    started = time.time()
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=300)
    elapsed = time.time() - started
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    count = int(found.group(1)) if found else 0
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 56 tests in total (16 from P1 plus 40 new)", count >= 56, count)
    check("unit tests: the run takes under 45 seconds", elapsed < 45, round(elapsed, 1))


def run_amendments():
    """Run the checks that were added after the first verdict (ai/p2/check_amendments.py)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    importlib.import_module("check_amendments").run(check, ndr_event)


def main():
    guarded("static checks", check_static)
    for name in ("app.dates", "app.pii", "app.understand", "app.replies", "app.db", "app.agent"):
        try:
            importlib.import_module(name)
        except Exception as error:
            print("FAIL import " + name + " :: " + repr(error))
            print("CHECK: FAIL")
            return 1
    guarded("dates and pii", check_dates_and_pii)
    guarded("understand", check_understand)
    guarded("replies", check_replies)
    guarded("database", check_database)
    guarded("scenarios", check_scenarios)
    guarded("replay", check_replay)
    guarded("amendments", run_amendments)
    guarded("unit tests", check_unit_tests)
    print("")
    if FAILURES:
        print("%d failed: %s" % (len(FAILURES), "; ".join(FAILURES)))
        print("CHECK: FAIL")
        return 1
    print("CHECK: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
