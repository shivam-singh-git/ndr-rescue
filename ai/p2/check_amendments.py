"""Checks added to piece P2 after the first verdict. check.py calls run()."""
import datetime
import importlib
import json

UTC = datetime.timezone.utc
FRIDAY = datetime.date(2026, 12, 25)
TEN_IN_THE_MORNING = datetime.datetime(2026, 12, 25, 4, 30, tzinfo=UTC)  # 10:00 IST


class Clock:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment


class CrashAfterWrite:
    """A TMS client whose first re-attempt reaches the TMS and then fails like a crash of our own process."""

    def __init__(self, inner):
        self.inner = inner
        self.crashed = False

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def schedule_reattempt(self, *arguments, **keywords):
        answer = self.inner.schedule_reattempt(*arguments, **keywords)
        if not self.crashed:
            self.crashed = True
            raise RuntimeError("simulated crash after the TMS accepted the write")
        return answer


def build(ndr_event):
    """A fake TMS, a database, a client factory and a clock. Agents are made on top, also twice."""
    fake_module = importlib.import_module("tests.fake_tms")
    tms = importlib.import_module("app.tms_client")
    events = [ndr_event(index, "CUSTOMER_NOT_REACHABLE", "en") for index in range(14)]
    for index in (3, 4, 5):
        events[index]["reason_code"] = "ADDRESS_ISSUE"
    events[10]["reason_code"] = "COD_NOT_READY"
    events[10]["cod_amount"] = None
    pincodes = json.load(open("fixtures/pincodes.json", encoding="utf-8"))
    serviceable = tuple(pincode for pincode, answer in pincodes.items() if answer.get("serviceable"))
    fake = fake_module.FakeTms(ndr_events=events, today=lambda: FRIDAY, serviceable_pincodes=serviceable)
    base = fake.start()
    limiter = tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
    clock = Clock(TEN_IN_THE_MORNING)

    def tms_for_key(api_key):
        return tms.TmsClient(api_key, base_url=base, limiter=limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    database = importlib.import_module("app.db").Database("sqlite:///:memory:")
    return fake, database, tms_for_key, clock


def new_agent(database, tms_for_key, clock):
    return importlib.import_module("app.agent").Agent(database, tms_for_key, now=clock.now)


def count_events(fake, awb, event):
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry["event"] == event])


def check_understand(check):
    understand = importlib.import_module("app.understand").understand
    for text in ("Please stop", "Stop please", "stop it", "message mat karo", "sms band karo", "no more messages",
                 "\u092e\u0948\u0938\u0947\u091c \u092e\u0924 \u0915\u0930\u094b", "dont msg me"):
        check("amendment: %r is an opt-out" % text, understand(text).get("intent") == "opt_out", understand(text).get("intent"))
    check("amendment: 'stop wasting my time' next to an insult stays abuse",
          understand("You people are useless idiots, stop wasting my time").get("intent") == "abusive")
    for text in ("Yes please", "Haan kar do", "Yes, thank you", "thanks", "\u0927\u0928\u094d\u092f\u0935\u093e\u0926", "\u0ba8\u0ba9\u0bcd\u0bb1\u0bbf"):
        check("amendment: %r is a yes" % text, understand(text).get("intent") == "yes", understand(text).get("intent"))
    cases = (
        ("Monday evening", {"intent": "reattempt", "weekday": 0, "slot": "evening"}),
        ("26th morning", {"intent": "reattempt", "day_of_month": 26, "slot": "morning"}),
        ("deliver on 28 Dec in the afternoon", {"intent": "reattempt", "day_of_month": 28, "slot": "afternoon"}),
        ("shanivar subah", {"intent": "reattempt", "weekday": 5, "slot": "morning"}),
        ("\u0938\u094b\u092e\u0935\u093e\u0930 \u0936\u093e\u092e", {"intent": "reattempt", "weekday": 0, "slot": "evening"}),
        ("\u0ba4\u0bbf\u0b99\u0bcd\u0b95\u0bb3\u0bcd \u0b95\u0bbe\u0bb2\u0bc8", {"intent": "reattempt", "weekday": 0, "slot": "morning"}),
    )
    for text, wanted in cases:
        got = understand(text)
        wrong = {key: got.get(key) for key in wanted if got.get(key) != wanted[key]}
        check("amendment: understand %r" % text, not wrong, wrong)
    got = understand("tomorrow evening")
    check("amendment: 'tomorrow evening' keeps its day offset and has no weekday",
          got.get("day_offset") == 1 and got.get("weekday") is None and got.get("day_of_month") is None, got)
    got = understand("House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021")
    check("amendment: '2nd Cross' in an address is not read as a date", got.get("intent") == "address" and got.get("day_of_month") is None, got)


def check_crash_and_restart(check, fake, database, tms_for_key, clock):
    crashing = {}

    def crashing_for_key(api_key):
        if api_key not in crashing:
            crashing[api_key] = CrashAfterWrite(tms_for_key(api_key))
        return crashing[api_key]

    first = new_agent(database, crashing_for_key, clock)
    conversation_id = first.start("DLVE000000", "test-key")["conversation_id"]
    first.receive(conversation_id, "Please come tomorrow evening")
    crashed = False
    try:
        first.receive(conversation_id, "Yes, correct")
    except RuntimeError:
        crashed = True
    check("amendment: the simulated crash happened after the TMS accepted the booking",
          crashed and count_events(fake, "DLVE000000", "REATTEMPT_SCHEDULED") == 1)
    second = new_agent(database, tms_for_key, clock)  # a restart: a new agent on the same database
    second.receive(conversation_id, "Yes, correct")
    check("amendment: a yes after a crash and a restart does not book again, and the conversation is resolved",
          count_events(fake, "DLVE000000", "REATTEMPT_SCHEDULED") == 1 and second.conversation(conversation_id)["state"] == "resolved",
          (count_events(fake, "DLVE000000", "REATTEMPT_SCHEDULED"), second.conversation(conversation_id)["state"]))
    keys = sorted({entry["idempotency_key"] for entry in fake.requests
                   if entry["idempotency_key"] and entry["path"].endswith("/DLVE000000/reattempt")})
    check("amendment: the retry after the crash sent the same Idempotency-Key", len(keys) == 1, keys)

    one = new_agent(database, tms_for_key, clock)
    conversation_id = one.start("DLVE000001", "test-key")["conversation_id"]
    one.receive(conversation_id, "tomorrow morning")
    two = new_agent(database, tms_for_key, clock)
    two.receive(conversation_id, "yes")
    check("amendment: a new Agent on the same database finishes the booking (the API key survives a restart)",
          fake.shipment("DLVE000001")["next_attempt"] == {"date": "2026-12-26", "slot": "morning"}
          and two.conversation(conversation_id)["state"] == "resolved", two.conversation(conversation_id)["state"])
    answer = two.receive(conversation_id, "Yes")
    check("amendment: a yes after the booking gets no reply and the state stays resolved",
          answer["messages"] == [] and two.conversation(conversation_id)["state"] == "resolved", answer)
    answer = two.receive(conversation_id, "thanks")
    check("amendment: thanks after the booking gets no reply either",
          answer["messages"] == [] and two.conversation(conversation_id)["state"] == "resolved", answer)
    two.receive(conversation_id, "STOP")
    view = two.conversation(conversation_id)
    check("amendment: STOP after a booking opts out and keeps the outcome of the booking",
          view["state"] == "opted_out" and view["outcome"] == "reattempt" and fake.shipment("DLVE000001")["opted_out"] is True,
          (view["state"], view["outcome"]))
    return two


def check_conversations(check, fake, agent):
    conversation_id = agent.start("DLVE000002", "test-key")["conversation_id"]
    answer = agent.receive(conversation_id, "Please stop")
    check("amendment: 'Please stop' opts the customer out with one confirmation",
          fake.shipment("DLVE000002")["opted_out"] is True and len(answer["messages"]) == 1
          and agent.conversation(conversation_id)["state"] == "opted_out", answer)

    conversation_id = agent.start("DLVE000003", "test-key")["conversation_id"]
    agent.receive(conversation_id, "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, pincode 560038")
    check("amendment: an address without a landmark is not confirmed yet",
          agent.conversation(conversation_id)["state"] == "open" and count_events(fake, "DLVE000003", "ADDRESS_UPDATED") == 0)
    agent.receive(conversation_id, "SBI ATM")
    check("amendment: a bare answer to the landmark question completes the address",
          agent.conversation(conversation_id)["state"] == "awaiting_confirmation", agent.conversation(conversation_id)["state"])
    agent.receive(conversation_id, "Yes, correct")
    address = fake.shipment("DLVE000003")["address"]
    check("amendment: the address is written with that landmark",
          (address.get("line1"), address.get("landmark"), address.get("pincode")) == ("Flat 302, Shanti Apartments, Sector 21", "SBI ATM", "560038"), address)

    conversation_id = agent.start("DLVE000004", "test-key")["conversation_id"]
    agent.receive(conversation_id, "Wrong address. It is House 14, 2nd Cross, Kamaraj Nagar, pin 600020")
    agent.receive(conversation_id, "near Hanuman temple")
    agent.receive(conversation_id, "yes")
    address = fake.shipment("DLVE000004")["address"]
    check("amendment: 'near Hanuman temple' as the answer gives the landmark without the word near",
          (address.get("line1"), address.get("landmark"), address.get("pincode")) == ("House 14, 2nd Cross, Kamaraj Nagar", "Hanuman temple", "600020"), address)

    conversation_id = agent.start("DLVE000005", "test-key")["conversation_id"]
    agent.receive(conversation_id, "pincode is 560038, near City Mall")
    agent.receive(conversation_id, "12 MG Road")
    agent.receive(conversation_id, "yes")
    address = fake.shipment("DLVE000005")["address"]
    check("amendment: a bare answer to the address question gives line1",
          (address.get("line1"), address.get("landmark"), address.get("pincode")) == ("12 MG Road", "City Mall", "560038"), address)

    def book(awb, text):
        conversation_id = agent.start(awb, "test-key")["conversation_id"]
        agent.receive(conversation_id, text)
        agent.receive(conversation_id, "yes")
        return fake.shipment(awb)["next_attempt"]

    check("amendment: 'Monday evening' on a Friday books Mon 28 Dec", book("DLVE000006", "Monday evening") == {"date": "2026-12-28", "slot": "evening"}, fake.shipment("DLVE000006")["next_attempt"])
    check("amendment: '26th morning' books Sat 26 Dec", book("DLVE000007", "26th morning") == {"date": "2026-12-26", "slot": "morning"}, fake.shipment("DLVE000007")["next_attempt"])
    check("amendment: 'Sunday morning' is moved to Mon 28 Dec after a yes", book("DLVE000008", "Sunday morning") == {"date": "2026-12-28", "slot": "morning"}, fake.shipment("DLVE000008")["next_attempt"])
    check("amendment: 'Wednesday evening' (30 Dec) is moved to Mon 28 Dec after a yes", book("DLVE000009", "Wednesday evening") == {"date": "2026-12-28", "slot": "evening"}, fake.shipment("DLVE000009")["next_attempt"])

    started = agent.start("DLVE000010", "test-key")
    answer = agent.receive(started["conversation_id"], "Can I pay online instead?")
    texts = [message["text"] for message in started["messages"] + answer["messages"]]
    check("amendment: no 'None' in the texts when the NDR has no amount",
          len(answer["messages"]) == 1 and all("None" not in text for text in texts), texts)


def run(check, ndr_event):
    """Run every amendment check. An exception here is caught by check.py as one failure."""
    check_understand(check)
    fake, database, tms_for_key, clock = build(ndr_event)
    try:
        agent = check_crash_and_restart(check, fake, database, tms_for_key, clock)
        check_conversations(check, fake, agent)
    finally:
        fake.stop()
