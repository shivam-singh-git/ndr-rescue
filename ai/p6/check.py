#!/usr/bin/env python3
"""Pass/fail checks for piece P6 (hardening after the two independent reviews).

No real LLM and no real TMS: a fake classifier and tests/fake_tms.py.
The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import datetime
import hashlib
import importlib
import io
import json
import logging
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)  # Monday 09:00 in India
PASSWORD = "desk-pass-1"
LIMITS = {"app/agent.py": 720, "app/understand.py": 440, "app/replies.py": 340, "app/db.py": 270, "app/pii.py": 80,
          "app/poller.py": 70, "app/web.py": 350, "app/main.py": 120}
YES = ("yes 👍", "ok 👍", "👍", "✅", "ok done 👍🏽", "yes go ahead", "haan bhai", "ok sir", "yes that is correct", "yes it is",
       "bilkul sahi", "हाँ जी बिल्कुल", "Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", "thank you", "ha", "haan haan", "fine")
NO = ("no thanks", "ji nahi", "nahi bhai", "galat hai", "not correct", "that is wrong", "गलत है", "sahi nahi hai", "सही नहीं है",
      "👎", "❌", "No", "नहीं", "இல்லை")
NEITHER = ("do you confirm?", "correct?", "ok?", "sahi hai?", "ha ha", "haha", "do you confirm")
OPT_OUT = ("please stop 🙏", "stop sending me this", "stop contacting me", "stop calling me", "do not text me", "message mat bhejiye",
           "mujhe message mat karo", "संदेश मत भेजो", "मैसेज मत भेजिए", "मैसेज बंद करो", "स्टॉप", "செய்தி அனுப்ப வேண்டாம்",
           "மெசேஜ் அனுப்பாதீர்கள்", "மெசேஜ் அனுப்ப வேண்டாம்", "You are useless, stop messaging me", "STOP", "Please stop",
           "stop bhejna band karo", "unsubscribe", "ok stop", "stop karo", "bas stop kar do", "yes stop", "stop bhai", "stop sir",
           "please unsubscribe me", "do not message me again")
KEPT = (("You people are useless idiots, stop wasting my time", "abusive"), ("तुम लोग बेकार हो, परेशान मत करो।", "abusive"),
        ("Pagal ho kya, baar baar message kyun", "abusive"), ("message me the payment link", "prepaid"),
        ("Please come tomorrow evening", "reattempt"), ("Flat 6, PM Road, Sector 5, 560038", "address"), ("pincode 56003", "address"),
        ("560038", "address"))
NOT_OPT_OUT = ("do not cancel, come tomorrow", "cancel mat karo", "dukaan band hai")
STOP_MAYBE = ("phone band tha, whatsapp karo", "mera phone band tha, message kar dena", "phone band ho gaya tha message kar dena",
              "Too many messages, stop", "Stop, no messages", "I don't want your messages", "message nahi chahiye",
              "बहुत मैसेज आ रहे हैं, बंद करो", "घर बंद था, कल मैसेज करें")
TIMES = (
    ("Somvaar ko aana", {"intent": "reattempt", "weekday": 0}), ("shaniwar shaam", {"weekday": 5, "slot": "evening"}),
    ("itwaar", {"weekday": 6}), ("வியாழக்கிழமை மாலை", {"weekday": 3, "slot": "evening"}), ("ஞாயிற்றுக்கிழமை", {"weekday": 6}),
    ("திங்கட்கிழமை காலை", {"weekday": 0, "slot": "morning"}), ("कल शाम को आना", {"intent": "reattempt", "day_offset": 1, "slot": "evening"}),
    ("आज रात", {"day_offset": 0, "slot": "evening"}), ("28/12 evening", {"intent": "reattempt", "day_of_month": 28, "slot": "evening"}),
    ("come on 28-12", {"day_of_month": 28}), ("28.12.2026 morning", {"day_of_month": 28, "slot": "morning"}),
    ("come at 10 am", {"intent": "reattempt", "slot": "morning", "day_offset": None}), ("tomorrow 6 pm", {"day_offset": 1, "slot": "evening"}),
    ("kal 2:30 pm", {"day_offset": 1, "slot": "afternoon"}), ("aaj 18:00 ke baad", {"day_offset": 0, "slot": "evening"}),
    ("tomorrow 11:30am", {"slot": "morning"}), ("tomorrow 12 pm", {"slot": "afternoon"}), ("tomorrow 5 p.m.", {"slot": "evening"}),
)
NOT_TIMES = ("निकल गया क्या", "गुजरात से हूँ", "6 baje aana", "13/13", "where is my order 1234567")
GAP = re.compile(r"\s[,.!?।]|\s{2,}|None|[{}]")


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


class Clock:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment

    def advance(self, seconds):
        self.moment = self.moment + datetime.timedelta(seconds=seconds)


class FakeClassifier:
    """Stands in for the LLM: records what it was asked and gives scripted answers."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.contexts = []

    def __call__(self, masked_text, context):
        self.calls.append(masked_text)
        self.contexts.append(dict(context))
        return self.answers.pop(0) if self.answers else None


def llm_answer(intent, day_offset=None, slot=None):
    return {"intent": intent, "day_offset": day_offset, "weekday": None, "day_of_month": None, "slot": slot,
            "input_tokens": 100, "output_tokens": 20}


def ndr_event(index, phone=None, reason_code="CUSTOMER_NOT_REACHABLE", language="en", ndr_id=None, city="Mumbai", brand="Plum"):
    return {
        "ndr_id": ndr_id or "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": brand, "reason_code": reason_code,
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": phone or "98%08d" % index, "preferred_language": language},
        "address": {"line1": "17, Old Temple Road", "city": city, "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


class World:
    """A fake TMS, one database, a clock, and agents that share them."""

    def __init__(self, events=None):
        fake_module = importlib.import_module("tests.fake_tms")
        self.tms = importlib.import_module("app.tms_client")
        self.fake = fake_module.FakeTms(ndr_events=events or [ndr_event(index) for index in range(5)], today=lambda: MONDAY)
        self.base = self.fake.start()
        self.limiter = self.tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
        self.clock = Clock(START)
        self.database = importlib.import_module("app.db").Database("sqlite:///:memory:")
        self.agent = self.new_agent()

    def tms_for_key(self, api_key):
        return self.tms.TmsClient(api_key, base_url=self.base, limiter=self.limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    def new_agent(self, classify=None):
        """A fresh Agent on the same database, as after a restart."""
        return importlib.import_module("app.agent").Agent(self.database, self.tms_for_key, now=self.clock.now, classify=classify)

    def start(self, index, agent=None):
        return (agent or self.agent).start("DLVE%06d" % index, "test-key")["conversation_id"]

    def shipment(self, index):
        return self.fake.shipment("DLVE%06d" % index)

    def stop(self):
        self.fake.stop()


def in_world(function):
    """Run one group of checks in its own world and always stop the fake TMS."""
    def run():
        world = World()
        try:
            function(world)
        finally:
            world.stop()
    return run


def agent_texts(view):
    return [message["text"] for message in view["messages"] if message["sender"] == "agent"]


def check_understand():
    module = importlib.import_module("app.understand")
    replies = importlib.import_module("app.replies")
    understand = module.understand
    for text in YES:
        check("understand: yes for %r" % text, understand(text)["intent"] == "yes", understand(text)["intent"])
    for text in NO:
        check("understand: no for %r" % text, understand(text)["intent"] == "no", understand(text)["intent"])
    for text in NEITHER:
        check("understand: neither yes nor no for %r" % text, understand(text)["intent"] not in ("yes", "no"), understand(text)["intent"])
    for text in OPT_OUT:
        check("understand: opt_out for %r" % text, understand(text)["intent"] == "opt_out", understand(text)["intent"])
    for text, wanted in KEPT:
        check("understand: still %s for %r" % (wanted, text[:44]), understand(text)["intent"] == wanted, understand(text)["intent"])
    for text in NOT_OPT_OUT:
        check("understand: neither a stop nor a maybe: %r" % text, understand(text)["intent"] not in ("opt_out", "stop_maybe"), understand(text)["intent"])
    for text in STOP_MAYBE:
        got = understand(text)
        check("understand: stop_maybe with conflict for %r" % text, got["intent"] == "stop_maybe" and got["conflict"] is True, (got["intent"], got["conflict"]))
    for language, names in replies.WEEKDAY_NAMES.items():
        wrong = [name for index, name in enumerate(names) if understand(name)["weekday"] != index]
        check("understand: every weekday name we write in %s is understood" % language, not wrong, wrong)
    for text, wanted in TIMES:
        got = understand(text)
        wrong = {key: got.get(key) for key in wanted if got.get(key) != wanted[key]}
        check("understand: %r" % text, not wrong, wrong)
    for text in NOT_TIMES:
        got = understand(text)
        check("understand: no day, slot or address in %r" % text,
              got["intent"] not in ("reattempt", "address") and got["slot"] is None and got["day_of_month"] is None, got)
    check("understand: a short pincode keeps its digits", understand("pincode 56003")["pincode"] == "56003")


@in_world
def check_yes_rules(world):
    agent = world.agent
    first = world.start(0)
    agent.receive(first, "I never ordered this. Cancel it.")
    agent.receive(first, "do you confirm?")
    check("agent: a question does not confirm a return",
          world.shipment(0)["status"] != "RTO_CONFIRMED" and agent.conversation(first)["state"] == "awaiting_confirmation",
          (world.shipment(0)["status"], agent.conversation(first)["state"]))
    agent.receive(first, "Yes, correct")
    check("agent: a plain yes after the question confirms it", world.shipment(0)["status"] == "RTO_CONFIRMED", world.shipment(0)["status"])
    second = world.start(1)
    agent.receive(second, "I never ordered this. Cancel it.")
    agent.receive(second, "ha ha")
    check("agent: laughter does not confirm a return", world.shipment(1)["status"] != "RTO_CONFIRMED")
    third = world.start(2)
    agent.receive(third, "Please come tomorrow evening")
    agent.receive(third, "yes 👍")
    check("agent: a yes with a thumbs up books", world.shipment(2)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, world.shipment(2)["next_attempt"])
    fourth = world.start(3)
    agent.receive(fourth, "kal shaam")
    agent.receive(fourth, "nahi, Budhvaar shaam")
    pending = agent.conversation(fourth)["pending"] or {}
    check("agent: a new weekday replaces the proposed day", pending.get("date") == "2026-12-23" and pending.get("slot") == "evening", pending)
    agent.receive(fourth, "Haan sahi hai")
    check("agent: the corrected day is booked", world.shipment(3)["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}, world.shipment(3)["next_attempt"])


@in_world
def check_hand_back(world):
    agent = world.agent
    first = world.start(0)
    agent.receive(first, "Please come tomorrow evening")
    agent.receive(first, "Yes, correct")
    agent.take_over(first)
    agent.hand_back(first)
    view = agent.conversation(first)
    check("hand back: a booked conversation is resolved again", view["state"] == "resolved" and view["outcome"] == "reattempt", (view["state"], view["outcome"]))
    before = len(view["messages"])
    for _ in range(2):
        world.clock.advance(4 * 3600)
        agent.tick()
    view = agent.conversation(first)
    check("hand back: no reminder afterwards and the delivery stays rescued",
          len(view["messages"]) == before and view["outcome"] == "reattempt" and view["state"] == "resolved", (len(view["messages"]), before, view["outcome"]))
    second = world.start(1)
    agent.receive(second, "You people are useless idiots, stop wasting my time")
    agent.take_over(second)
    agent.hand_back(second)
    check("hand back: a conversation closed after abuse stays closed", agent.conversation(second)["state"] == "closed", agent.conversation(second)["state"])
    third = world.start(2)
    agent.take_over(third)
    agent.hand_back(third)
    check("hand back: an open conversation is open again", agent.conversation(third)["state"] == "open")


def crash(*arguments, **named):
    raise RuntimeError("the process died here")


@in_world
def check_stop(world):
    first = world.start(0)
    broken = world.new_agent()
    broken._record_opt_out = crash
    try:
        broken.receive(first, "STOP")
    except RuntimeError:
        pass
    restarted = world.new_agent()
    restarted.tick()
    view = restarted.conversation(first)
    check("stop: after a crash in the middle, tick tells the TMS and silences the conversation",
          world.shipment(0)["opted_out"] is True and view["state"] == "opted_out", (world.shipment(0)["opted_out"], view["state"]))
    before = len(agent_texts(view))
    world.clock.advance(4 * 3600)
    restarted.tick()
    check("stop: no message after that", len(agent_texts(restarted.conversation(first))) == before)

    agent = world.agent
    third = world.start(2)
    world.fake.fail_next(1, status=422)
    agent.receive(third, "STOP")
    calls = len(world.fake.requests)
    agent.tick()
    agent.tick()
    check("stop: an opt-out that the TMS refused is not sent again by tick",
          len(world.fake.requests) == calls and agent.conversation(third)["state"] == "opted_out", (len(world.fake.requests), calls))


@in_world
def check_stop_maybe(world):
    agent = world.agent
    first = world.start(0)
    answer = agent.receive(first, "phone band tha, whatsapp karo")
    view = agent.conversation(first)
    check("stop maybe: without an LLM the customer gets one hint and nothing else changes",
          len(answer["messages"]) == 1 and "STOP" in answer["messages"][0]["text"] and view["state"] == "open"
          and world.shipment(0)["opted_out"] is False, (answer, view["state"]))
    for _ in range(3):
        agent.receive(first, "Too many messages, stop")
    check("stop maybe: hints do not count as unclear messages", agent.conversation(first)["state"] == "open", agent.conversation(first)["state"])
    agent.receive(first, "STOP")
    check("stop maybe: the plain STOP after the hint opts out", world.shipment(0)["opted_out"] is True and agent.conversation(first)["state"] == "opted_out")

    asked = FakeClassifier([llm_answer("opt_out")])
    agent = world.new_agent(asked)
    second = world.start(1, agent)
    agent.receive(second, "Too many messages, stop")
    check("stop maybe: the LLM says opt_out, so the customer is opted out",
          len(asked.calls) == 1 and world.shipment(1)["opted_out"] is True and agent.conversation(second)["state"] == "opted_out", len(asked.calls))

    asked = FakeClassifier([llm_answer("reattempt", None, None)])
    agent = world.new_agent(asked)
    third = world.start(2, agent)
    agent.receive(third, "phone band tha, kal shaam whatsapp karke aana")
    view = agent.conversation(third)
    pending = view["pending"] or {}
    check("stop maybe: the LLM says re-attempt, the rules give tomorrow evening, and nobody is opted out",
          view["state"] == "awaiting_confirmation" and pending.get("date") == "2026-12-22" and pending.get("slot") == "evening"
          and world.shipment(2)["opted_out"] is False, (view["state"], pending))

    asked = FakeClassifier([llm_answer("yes")])
    agent = world.new_agent(asked)
    fourth = world.start(3, agent)
    agent.receive(fourth, "I never ordered this. Cancel it.")
    answer = agent.receive(fourth, "I don't want your messages")
    check("stop maybe: a yes from the LLM confirms nothing, the customer gets the hint",
          world.shipment(3)["status"] != "RTO_CONFIRMED" and len(answer["messages"]) == 1 and "STOP" in answer["messages"][0]["text"], answer)
    replies = importlib.import_module("app.replies")
    hints = replies.TEMPLATES.get("stop_hint", {})
    check("stop maybe: the hint exists in four languages and names STOP in each", len(hints) == 4 and all("STOP" in text for text in hints.values()), sorted(hints))


def check_stop_twice():
    world = World([ndr_event(0, phone="9811111111"), ndr_event(1, phone="+91 98111 11111"), ndr_event(2),
                   ndr_event(3, phone="9000000001", ndr_id="NDRS000000A3"), ndr_event(4, phone="9000000001", ndr_id="NDRS000000A4")])
    try:
        agent = world.agent
        first = world.start(0)
        agent.receive(first, "STOP")
        second = world.start(1)
        view = agent.conversation(second)
        check("stop: the same phone written with +91 starts silent", view["state"] == "opted_out" and not agent_texts(view), (view["state"], agent_texts(view)))
        answer = agent.receive(second, "STOP")
        check("stop: a STOP in a silent conversation reaches the TMS and gets no reply",
              world.shipment(1)["opted_out"] is True and answer["messages"] == [], (world.shipment(1)["opted_out"], answer))
        third = world.start(3)
        agent.receive(third, "STOP")
        fourth = world.start(4)
        view = agent.conversation(fourth)
        check("stop: NDRs from the sandbox test endpoint share a phone, so a STOP on one does not silence the next",
              world.shipment(3)["opted_out"] is True and view["state"] == "open" and len(agent_texts(view)) == 1, (view["state"], agent_texts(view)))
        other = dict(ndr_event(9, phone="9811111111"), ndr_id="NDRX00009", awb="DLVX000009")
        started = agent.start_with_ndr(other, "another-tenant-key")
        check("stop: a STOP in one tenant does not silence the same phone in another tenant",
              len(started["messages"]) == 1 and agent.conversation(started["conversation_id"])["state"] == "open", started)
        pii = importlib.import_module("app.pii")
        check("pii: the phone hash differs per tenant", pii.hash_phone("9811111111", "t1") != pii.hash_phone("9811111111", "t2"))
    finally:
        world.stop()


@in_world
def check_start_gaps(world):
    item = world.tms_for_key("test-key").get_ndr("DLVE000000")
    broken = world.new_agent()
    broken._say = crash
    try:
        broken.start_with_ndr(item, "test-key")
    except RuntimeError:
        pass
    restarted = world.new_agent()
    again = restarted.start_with_ndr(item, "test-key")
    check("start: a conversation that lost its opener gets it on the next start",
          again.get("created") is False and len(again.get("messages", [])) == 1 and again["messages"][0]["text"].strip() != "", again)
    third = restarted.start_with_ndr(item, "test-key")
    check("start: and only once", len(third.get("messages", [])) == 1 and third["conversation_id"] == again["conversation_id"], third)
    check("start: the id is c and 16 hex digits", re.fullmatch(r"c[0-9a-f]{16}", again["conversation_id"]) is not None)

    agent = world.agent
    made = []
    for number, language in enumerate(("en", "hi", "ta", None)):
        bare = {"ndr_id": "NDRG%05d" % number, "awb": "DLVG%06d" % number, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
                "payment_mode": "COD", "cod_amount": 499, "customer": {"phone": None, "preferred_language": language}, "address": None}
        started = agent.start_with_ndr(bare, "test-key")
        made.append(started["conversation_id"])
        text = started["messages"][0]["text"] if started["messages"] else ""
        check("start: an NDR with gaps (language %s) gets a clean opener" % language, text != "" and not GAP.search(text), text)
    world.clock.advance(3 * 3600)
    agent.tick()
    reminder = agent_texts(agent.conversation(made[0]))[-1]
    check("start: the reminder without a name is clean too", not GAP.search(reminder), reminder)
    agent.receive(made[0], "STOP")
    extra = {"ndr_id": "NDRG00009", "awb": "DLVG000009", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "payment_mode": "COD",
             "cod_amount": 499, "customer": {"phone": None, "preferred_language": "en"}, "address": None}
    started = agent.start_with_ndr(extra, "test-key")
    check("start: a STOP from one customer without a phone does not silence another one",
          len(started["messages"]) == 1 and agent.conversation(started["conversation_id"])["state"] == "open")


@in_world
def check_llm_fill(world):
    asked = FakeClassifier([llm_answer("reattempt", None, "evening")])
    agent = world.new_agent(asked)
    first = world.start(0, agent)
    agent.receive(first, "come tomorrow after office hours")
    check("llm: asked once when the rules have the day but no slot",
          len(asked.calls) == 1 and agent.conversation(first)["state"] == "awaiting_confirmation", (len(asked.calls), agent.conversation(first)["state"]))
    agent.receive(first, "Yes, correct")
    check("llm: its slot is booked with the day of the rules", world.shipment(0)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, world.shipment(0)["next_attempt"])

    asked = FakeClassifier([llm_answer("reattempt", 2, "morning")])
    agent = world.new_agent(asked)
    second = world.start(1, agent)
    agent.receive(second, "tomorrow")
    pending = agent.conversation(second)["pending"] or {}
    check("llm: never replaces the day that the rules found", pending.get("date") == "2026-12-22" and pending.get("slot") == "morning", pending)

    asked = FakeClassifier([llm_answer("rto")])
    agent = world.new_agent(asked)
    third = world.start(2, agent)
    agent.receive(third, "tomorrow")
    view = agent.conversation(third)
    pending = view["pending"] or {}
    check("llm: another intent from the LLM does not overrule a re-attempt of the rules (day kept, default slot)",
          len(asked.calls) == 1 and view["state"] == "awaiting_confirmation" and pending.get("date") == "2026-12-22"
          and pending.get("slot") == "evening", (view["state"], pending))

    asked = FakeClassifier([])
    agent = world.new_agent(asked)
    fourth = world.start(3, agent)
    agent.receive(fourth, "Please come tomorrow evening")
    check("llm: not asked when the rules have day and slot", len(asked.calls) == 0, len(asked.calls))
    prompt = importlib.import_module("app.llm").build_request("x", {"reason_code": "CUSTOMER_NOT_REACHABLE", "state": "open", "pending_kind": None})["system"]
    check("llm: the prompt explains clock times and after-work wording", "17:00" in prompt and "office" in prompt.lower())


@in_world
def check_pii_and_logs(world):
    pii = importlib.import_module("app.pii")
    same = {pii.hash_phone("+91 98111 11111"), pii.hash_phone("09811111111"), pii.hash_phone("9811111111"), pii.hash_phone("98111-11111")}
    check("pii: one phone number gives one hash, however it is written", len(same) == 1 and re.fullmatch(r"[0-9a-f]{64}", same.pop()) is not None)
    sample = "c0123456789abcdef"
    check("pii: log_id is the first 8 hex digits of the SHA-256 of the id", pii.log_id(sample) == hashlib.sha256(sample.encode("utf-8")).hexdigest()[:8])
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        first = world.start(0)
        world.agent.receive(first, "Please come tomorrow evening")
        world.agent.receive(first, "Yes, correct")
        world.agent.take_over(first)
        world.agent.hand_back(first)
        world.agent.tick()
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    check("logs: the conversation id is in no log line", first not in stream.getvalue(), stream.getvalue()[:300])


@in_world
def check_proposals(world):
    agent = world.agent
    first = world.start(0)
    agent.receive(first, "Please deliver tomorrow")
    view = agent.conversation(first)
    pending = view["pending"] or {}
    check("proposal: a day without a slot gets a full proposal with the default slot",
          view["state"] == "awaiting_confirmation" and pending.get("date") == "2026-12-22" and pending.get("slot") == "evening", (view["state"], pending))
    agent.receive(first, "Yes, correct")
    check("proposal: a yes books it", world.shipment(0)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, world.shipment(0)["next_attempt"])
    second = world.start(1)
    agent.receive(second, "evening")
    view = agent.conversation(second)
    pending = view["pending"] or {}
    check("proposal: a slot without a day proposes today when that slot is still open",
          view["state"] == "awaiting_confirmation" and pending.get("date") == "2026-12-21" and pending.get("slot") == "evening", (view["state"], pending))
    third = world.start(2)
    agent.receive(third, "tomorrow")
    agent.receive(third, "morning")
    view = agent.conversation(third)
    pending = view["pending"] or {}
    check("proposal: the customer can still change the default slot",
          view["state"] == "awaiting_confirmation" and pending.get("date") == "2026-12-22" and pending.get("slot") == "morning", (view["state"], pending))
    check("proposal: nothing is booked without the yes", world.shipment(1)["next_attempt"] is None and world.shipment(2)["next_attempt"] is None)
    moment = world.database.query("SELECT attempted_at FROM conversations WHERE id = ?", (first,))
    check("start: the time of the failed attempt is stored", moment and moment[0]["attempted_at"] == "2026-12-21T03:00:00.000Z", moment)


def check_rules_own_time():
    world = World([ndr_event(0), ndr_event(1), ndr_event(2, reason_code="ADDRESS_ISSUE"), ndr_event(3, language="ta")])
    try:
        asked = FakeClassifier([llm_answer("reattempt", 2, "morning")])
        agent = world.new_agent(asked)
        first = world.start(0, agent)
        agent.receive(first, "do not cancel, come tomorrow evening")
        pending = agent.conversation(first)["pending"] or {}
        check("llm: the day and slot of the rules win over the LLM's", len(asked.calls) == 1 and pending.get("date") == "2026-12-22" and pending.get("slot") == "evening", pending)

        asked = FakeClassifier([llm_answer("yes")])
        agent = world.new_agent(asked)
        second = world.start(1, agent)
        agent.receive(second, "I never ordered this. Cancel it.")
        agent.receive(second, "do not cancel")
        check("llm: a yes from the LLM does not confirm when the rules saw a conflict", world.shipment(1)["status"] != "RTO_CONFIRMED", world.shipment(1)["status"])

        asked = FakeClassifier([llm_answer("reattempt", 1, "evening")])
        agent = world.new_agent(asked)
        third = world.start(2, agent)
        agent.receive(third, "what is the cricket score")
        check("llm: never asked in an ADDRESS_ISSUE conversation", len(asked.calls) == 0, asked.calls)

        agent = world.new_agent()
        fourth = world.start(3, agent)
        agent.receive(fourth, "நாளை மாலை வாருங்கள்")
        agent.receive(fourth, "ok")
        last = agent_texts(agent.conversation(fourth))[-1]
        check("language: an ok does not switch a Tamil conversation to English",
              world.shipment(3)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"} and re.search(r"[\u0B80-\u0BFF]", last) is not None, last)
    finally:
        world.stop()


def reattempt_keys(world, index):
    return {entry["idempotency_key"] for entry in world.fake.requests
            if entry["idempotency_key"] and entry["path"].endswith("/DLVE%06d/reattempt" % index)}


@in_world
def check_unfinished_writes(world):
    agent = world.agent
    first = world.start(0)
    agent.receive(first, "Please come tomorrow evening")
    world.fake.fail_next(80, status=500)
    agent.receive(first, "Yes, correct")
    check("retry: a write that keeps failing goes to the desk", agent.conversation(first)["state"] == "needs_human" and world.shipment(0)["next_attempt"] is None)
    world.fake.fail_next(0)
    result = agent.retry_write(first)
    check("retry: retry_write books it with the same key",
          world.shipment(0)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"} and result == {"state": "resolved"}
          and len(reattempt_keys(world, 0)) == 1, (result, reattempt_keys(world, 0)))

    client = make_app(world).test_client()
    client.post("/api/console/login", json={"password": PASSWORD})
    second = world.start(1)
    agent.receive(second, "Please come tomorrow evening")
    world.fake.fail_next(80, status=500)
    agent.receive(second, "Yes, correct")
    world.fake.fail_next(0)
    response = client.post("/api/console/conversations/%s/retry" % second)
    check("retry: the console route does the same", response.status_code == 200 and response.get_json() == {"state": "resolved"}
          and world.shipment(1)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, (response.status_code, response.get_json(silent=True)))
    check("retry: an unknown id is 404", client.post("/api/console/conversations/c0000000000000000/retry").status_code == 404)

    third = world.start(2)
    agent.receive(third, "Please come tomorrow evening")
    broken = world.new_agent()
    broken._call_tms = crash
    try:
        broken.receive(third, "Yes, correct")
    except RuntimeError:
        pass
    restarted = world.new_agent()
    restarted.tick()
    check("tick: a fresh unfinished write is left alone for two minutes", world.shipment(2)["next_attempt"] is None)
    world.clock.advance(180)
    restarted.tick()
    check("tick: after that it finishes the write with the stored key",
          world.shipment(2)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"} and restarted.conversation(third)["state"] == "resolved"
          and len(reattempt_keys(world, 2)) == 1, (world.shipment(2)["next_attempt"], restarted.conversation(third)["state"]))


@in_world
def check_hooks(world):
    client = make_app(world).test_client()
    response = client.post("/api/eval/conversations/", json={"awb": "DLVE000000", "tms_api_key": "test-key"})
    started = response.get_json(silent=True) or {}
    check("hooks: the start hook also answers with a slash at the end", response.status_code == 200 and "conversation_id" in started, (response.status_code, started))
    conversation_id = started.get("conversation_id", "")
    path = "/api/eval/conversations/%s/messages" % conversation_id
    response = client.post(path, data=json.dumps({"text": "Please come tomorrow evening"}))
    answer = response.get_json(silent=True) or {}
    check("hooks: a JSON body without a Content-Type header is read", response.status_code == 200 and len(answer.get("messages", [])) == 1, (response.status_code, answer))
    world.agent._answer = crash
    response = client.post(path, json={"text": "Yes, correct"})
    answer = response.get_json(silent=True) or {}
    view = world.agent.conversation(conversation_id)
    details = [event["detail"] for event in view["events"] if event["kind"] == "HANDED_TO_OPS"]
    check("hooks: an internal error hands the conversation to the desk and still answers 200",
          response.status_code == 200 and len(answer.get("messages", [])) == 1 and view["state"] == "needs_human" and "internal_error" in details,
          (response.status_code, answer, view["state"], details))


def check_pii_replay():
    if not os.path.isfile("pack/sample_conversations.jsonl"):
        print("skip the replay for personal data: pack/ is not here")
        return
    samples = [json.loads(line) for line in open("pack/sample_conversations.jsonl", encoding="utf-8") if line.strip()]
    events = [ndr_event(index, reason_code=sample["reason_code"], language=None if sample["language"] == "hinglish" else sample["language"],
                        city=sample["city"], brand=sample["brand"]) for index, sample in enumerate(samples)]
    world = World(events)
    try:
        asked = FakeClassifier([])
        agent = world.new_agent(asked)
        errors = 0
        for index, sample in enumerate(samples):
            try:
                conversation_id = world.start(index, agent)
                for turn in sample["customer_turns"]:
                    agent.receive(conversation_id, turn)
            except Exception:
                errors += 1
        sent = "\n".join(asked.calls).lower()
        check("replay: all 300 sample chats run without an exception", errors == 0, errors)
        check("replay: no name and no long number reaches the LLM",
              "asha" not in sent and "kumar" not in sent and re.search(r"[0-9]{3,}", sent) is None, re.findall(r"[0-9]{3,}", sent)[:5])
        leaked = [sample["conversation_id"] for sample in samples if sample["gold"]["action"] == "address_update"
                  and any(str(sample["gold"].get(part) or "~").lower() in sent for part in ("line1", "landmark", "pincode"))]
        check("replay: no address line, landmark or pincode of the samples reaches the LLM", not leaked, leaked[:5])
        check("replay: no LLM call comes from an ADDRESS_ISSUE conversation",
              not [context for context in asked.contexts if context.get("reason_code") == "ADDRESS_ISSUE"])
        print("note: %d of the sample messages went to the (fake) LLM" % len(asked.calls))
    finally:
        world.stop()


def check_replies():
    replies = importlib.import_module("app.replies")
    texts = [text for by_language in replies.TEMPLATES.values() for text in by_language.values()]
    joined = "\n".join(texts)
    check("replies: Hindi says पास का लैंडमार्क", "पास की पहचान" not in joined and "पास का लैंडमार्क" in joined)
    check("replies: Tamil does not inflect பின்கோடு", "பின்கோடை" not in joined and "பின்கோடுக்கு" not in joined and "பின்கோடு எண்" in joined)
    source = open("app/agent.py", encoding="utf-8").read()
    check("agent.py: a space after the comma in the call with **replies", ",**" not in source)


def make_app(world, **overrides):
    settings = {"eval_hooks": True, "console_password": PASSWORD, "secret_key": "check-secret-key", "internal_token": "sched-token-1",
                "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 1, "usd_inr": 90.0}
    settings.update(overrides)
    return importlib.import_module("app.web").create_app(world.agent, settings)


@in_world
def check_web(world):
    secure = make_app(world, cookie_secure=True).test_client()
    response = secure.get("/health")
    check("web: GET /health answers like /healthz", response.status_code == 200 and response.get_json() == {"ok": True})
    cookie = secure.post("/api/console/login", json={"password": PASSWORD}).headers.get("Set-Cookie", "")
    check("web: with cookie_secure the session cookie is Secure, HttpOnly and SameSite=Lax",
          "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie, cookie.split(";")[1:])
    # A Secure cookie is not sent back over plain http, so the logged-in call uses an app without that setting.
    plain = make_app(world, demo_tms_api_key="wrong-key").test_client()
    cookie = plain.post("/api/console/login", json={"password": PASSWORD}).headers.get("Set-Cookie", "")
    check("web: without cookie_secure the cookie is not Secure, but still HttpOnly and SameSite=Lax",
          "Secure" not in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie, cookie.split(";")[1:])
    response = plain.post("/api/console/test-ndr", json={"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Test"})
    answer = response.get_json(silent=True) or {}
    check("web: a refused demo key on test-ndr is 502 DEMO_KEY_REFUSED, not 401",
          response.status_code == 502 and answer.get("error", {}).get("code") == "DEMO_KEY_REFUSED", (response.status_code, answer))


class FlakyAgent:
    """An agent that fails on one NDR, to act out a malformed item."""

    def __init__(self, real):
        self.real = real

    def start_with_ndr(self, item, tms_api_key):
        if item["awb"] == "DLVE000001":
            raise ValueError("bad item")
        return self.real.start_with_ndr(item, tms_api_key)


@in_world
def check_poller(world):
    poller = importlib.import_module("app.poller")
    cursor = {"page": 1}
    result = poller.poll_new_ndrs(FlakyAgent(world.agent), world.tms_for_key("test-key"), "test-key", cursor)
    check("poller: one bad NDR is skipped and the others still start",
          result.get("started") == 4 and result.get("skipped") == 1 and result.get("seen") == 5, result)
    result = poller.poll_new_ndrs(world.agent, world.tms_for_key("test-key"), "test-key", cursor)
    check("poller: a clean poll reports skipped 0 and picks up the one that failed", result.get("skipped") == 0 and result.get("started") == 1, result)


def check_main():
    env = dict(os.environ, DATABASE_URL="sqlite:///:memory:", CONSOLE_PASSWORD="pw-1\n", SECRET_KEY="secret-1\n",
               INTERNAL_TOKEN="token-1 \n", DEMO_TMS_API_KEY="demo-key\n", COOKIE_SECURE="1\n")
    env.pop("ANTHROPIC_API_KEY", None)
    code = ("import app.main as main\n"
            "client = main.app.test_client()\n"
            "login = client.post('/api/console/login', json={'password': 'pw-1'})\n"
            "print(login.status_code, 'Secure' in login.headers.get('Set-Cookie', ''))\n"
            "print(client.post('/internal/tick', headers={'X-Internal-Token': 'token-1'}).status_code)\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    lines = run.stdout.split()
    check("main: values from the environment are stripped, and COOKIE_SECURE=1 works", lines == ["200", "True", "200"], (run.stdout + run.stderr)[-400:])
    example = open(".env.example", encoding="utf-8").read() if os.path.isfile(".env.example") else ""
    check(".env.example lists COOKIE_SECURE", "COOKIE_SECURE" in example)


def check_limits():
    for path, limit in LIMITS.items():
        count = len(open(path, encoding="utf-8").read().splitlines())
        check("%s has at most %d lines" % (path, limit), count <= limit, count)


def earlier_piece(path):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=2400)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    if os.path.isfile("app/pages.py"):
        earlier_piece("ai/p5/check.py")
    elif os.path.isfile("app/llm.py"):
        earlier_piece("ai/p4/check.py")
    else:
        earlier_piece("ai/p3/check.py")
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 200 tests in total", found is not None and int(found.group(1)) >= 200, found.group(1) if found else None)


def main():
    guarded("limits", check_limits)
    guarded("understand", check_understand)
    guarded("yes rules", check_yes_rules)
    guarded("hand back", check_hand_back)
    guarded("stop", check_stop)
    guarded("stop twice", check_stop_twice)
    guarded("stop maybe", check_stop_maybe)
    guarded("start and gaps", check_start_gaps)
    guarded("llm fill", check_llm_fill)
    guarded("proposals", check_proposals)
    guarded("rules own time", check_rules_own_time)
    guarded("unfinished writes", check_unfinished_writes)
    guarded("hooks", check_hooks)
    guarded("replay for personal data", check_pii_replay)
    guarded("pii and logs", check_pii_and_logs)
    guarded("replies", check_replies)
    guarded("web", check_web)
    guarded("poller", check_poller)
    guarded("main", check_main)
    guarded("earlier pieces and unit tests", check_earlier_pieces_and_tests)
    print("")
    if FAILURES:
        print("%d failed: %s" % (len(FAILURES), "; ".join(FAILURES)))
        print("CHECK: FAIL")
        return 1
    print("CHECK: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
