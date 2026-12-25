#!/usr/bin/env python3
"""Pass/fail checks for piece P7 (fixes before the service goes live).

No real database server, no real LLM and no real TMS: a fake connection and tests/fake_tms.py.
The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import datetime
import importlib
import io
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
TOKEN = "sched-token-1"
LIMITS = {"app/agent.py": 760, "app/understand.py": 440, "app/db.py": 300, "app/replies.py": 340, "app/poller.py": 80,
          "app/web.py": 350, "app/main.py": 125, "app/pages.py": 335}
YES_PHRASES = ("yes that is correct", "yes that is right", "yes that's correct", "yes that's right", "that is correct", "that is right",
               "that's correct", "that's right", "thats correct", "thats right", "yes it is", "it is correct", "it is right",
               "this is correct", "yes this is correct", "all good", "all ok", "Yes, that is correct please", "that's right bhai")
STILL_YES = ("yes go ahead", "haan bhai", "ok sir", "Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", "thank you", "ok done 👍🏽",
             "bilkul sahi", "haan haan", "ha", "Yes please", "Haan kar do", "👍")
NO_PHRASES = ("that is wrong", "that's wrong", "thats wrong", "this is wrong", "it is wrong", "that is not right", "that is not correct",
              "that's not right", "that's not correct", "ok 👎", "yes ❌", "✖", "no thanks", "ji nahi", "galat hai", "not correct")
NOT_YES = ("is it done", "is this correct", "is it ok", "is that right", "is it confirmed", "all ok is it", "ok ha ha", "ha ha ok",
           "ok lol", "yes haha", "that is it", "it is", "do you confirm", "ok?")
KEEP = (("do not cancel, come tomorrow", "reattempt"), ("don't cancel, deliver tomorrow evening", "reattempt"),
        ("cancel mat karo", "unclear"), ("do not cancel", "unclear"), ("रद्द मत करो", "unclear"))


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


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Clock:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment

    def advance(self, seconds):
        self.moment = self.moment + datetime.timedelta(seconds=seconds)


def ndr_event(index, brand="Plum", name="Asha Kumar"):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": brand, "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": name, "phone": "98%08d" % index, "preferred_language": "en"},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


class World:
    """A fake TMS, one database, a clock and an agent."""

    def __init__(self, events=None):
        self.tms = importlib.import_module("app.tms_client")
        self.fake = importlib.import_module("tests.fake_tms").FakeTms(ndr_events=events or [ndr_event(index) for index in range(7)], today=lambda: MONDAY)
        self.base = self.fake.start()
        self.limiter = self.tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
        self.clock = Clock(START)
        self.database = importlib.import_module("app.db").Database("sqlite:///:memory:")
        self.agent = importlib.import_module("app.agent").Agent(self.database, self.tms_for_key, now=self.clock.now)

    def tms_for_key(self, api_key):
        return self.tms.TmsClient(api_key, base_url=self.base, limiter=self.limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    def start(self, index):
        return self.agent.start("DLVE%06d" % index, "test-key")["conversation_id"]

    def shipment(self, index):
        return self.fake.shipment("DLVE%06d" % index)

    def app(self, **overrides):
        settings = {"eval_hooks": True, "console_password": PASSWORD, "secret_key": "check-secret-key", "internal_token": TOKEN,
                    "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 1, "usd_inr": 90.0, "message_fee_inr": 0.0}
        settings.update(overrides)
        return importlib.import_module("app.web").create_app(self.agent, settings)

    def stop(self):
        self.fake.stop()


def last_said(view):
    """The template of the newest agent message, read from the timeline."""
    said = [event["detail"] for event in view["events"] if event["kind"] == "AGENT_MESSAGE"]
    return said[-1] if said else None


class Lost(Exception):
    """Stands in for psycopg's error when the server has gone away."""


class OtherError(Exception):
    """Any error that has nothing to do with the connection."""


class FakeCursor:
    rowcount = 1

    def fetchall(self):
        return [{"n": 1}]


class FakeConnection:
    """A database connection that can be told to fail."""

    def __init__(self, fail_times):
        self.closed = False
        self.broken = False
        self.fail_times = fail_times
        self.error = None
        self.statements = []

    def execute(self, sql, parameters=()):
        if self.error is not None:
            raise self.error("not about the connection")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise Lost("server closed the connection unexpectedly")
        self.statements.append(sql)
        return FakeCursor()

    def close(self):
        self.closed = True


def check_database():
    db = importlib.import_module("app.db")
    source = read("app/db.py")
    check("db: a connect timeout and keepalives are set",
          all(word in source for word in ("connect_timeout", "keepalives_idle", "keepalives_interval", "keepalives_count")))
    check("db: the two functions that the check replaces exist",
          callable(getattr(db, "_connect_postgresql", None)) and callable(getattr(db, "_connection_errors", None)))
    made, plan = [], {"fail": [1]}

    def connect(url):
        made.append(FakeConnection(plan["fail"].pop(0) if plan["fail"] else 0))
        return made[-1]

    old = (db._connect_postgresql, getattr(db, "_connection_errors", None))
    db._connect_postgresql, db._connection_errors = connect, (lambda: (Lost,))
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        database = db.Database("postgresql://user:topsecretpw@host/name")
        rows = database.query("SELECT 1 AS n WHERE 1 = ?", (1,))
        check("db: a lost connection is reopened and the statement runs once more",
              rows == [{"n": 1}] and len(made) == 2 and made[1].statements == ["SELECT 1 AS n WHERE 1 = %s"], (rows, len(made)))
        made[-1].closed = True
        changed = database.execute("UPDATE x SET y = ?", (1,))
        check("db: a closed connection is replaced before the statement", len(made) == 3 and changed == 1 and made[2].statements == ["UPDATE x SET y = %s"], len(made))
        made[-1].broken = True
        database.query("SELECT 2")
        check("db: a broken connection is replaced too", len(made) == 4, len(made))
        made[-1].fail_times, plan["fail"] = 5, [5]
        raised = False
        try:
            database.query("SELECT 3")
        except Lost:
            raised = True
        check("db: a second failure in a row reaches the caller", raised and len(made) == 5, (raised, len(made)))
        database.query("SELECT 4")
        count = len(made)
        made[-1].error = OtherError
        raised = False
        try:
            database.query("SELECT 5")
        except OtherError:
            raised = True
        check("db: an error that is not about the connection is not retried", raised and len(made) == count, (raised, len(made), count))
    finally:
        db._connect_postgresql, db._connection_errors = old
        root.removeHandler(handler)
        root.setLevel(old_level)
    logged = stream.getvalue()
    check("db: a reopened connection is logged, without the URL", "database connection reopened" in logged and "topsecretpw" not in logged, logged[:200])
    plain = db.Database("sqlite:///:memory:")
    plain.execute("CREATE TABLE t (n INTEGER)")
    plain.execute("INSERT INTO t (n) VALUES (?)", (7,))
    check("db: SQLite still works", plain.query("SELECT n FROM t") == [{"n": 7}])


def check_understand():
    understand = importlib.import_module("app.understand").understand
    for text in YES_PHRASES + STILL_YES:
        check("understand: yes for %r" % text, understand(text)["intent"] == "yes", understand(text)["intent"])
    for text in NO_PHRASES:
        check("understand: no for %r" % text, understand(text)["intent"] == "no", understand(text)["intent"])
    for text in NOT_YES:
        check("understand: not a yes: %r" % text, understand(text)["intent"] != "yes", understand(text)["intent"])
    for text, wanted in KEEP:
        got = understand(text)
        check("understand: %r is %s, never a return" % (text, wanted), got["intent"] == wanted and got["conflict"] is True, (got["intent"], got["conflict"]))
    check("understand: 'do not cancel, come tomorrow' keeps its day", understand("do not cancel, come tomorrow")["day_offset"] == 1)
    replies = importlib.import_module("app.replies")
    check("replies: FUTURE_DELIVERY_REQUESTED gets its own opener",
          replies.opener_key("FUTURE_DELIVERY_REQUESTED") == "open_future_delivery" and replies.opener_key("FUTURE_DELIVERY") == "open_future_delivery"
          and replies.opener_key("SOMETHING_ELSE") == "open_other", replies.opener_key("FUTURE_DELIVERY_REQUESTED"))


def check_open_question():
    world = World()
    try:
        agent = world.agent
        first = world.start(0)
        agent.receive(first, "I never ordered this. Cancel it.")
        hint = agent.receive(first, "message nahi chahiye")
        agent.receive(first, "haan")
        view = agent.conversation(first)
        check("yes after the hint: nothing is written and the cancel question comes again",
              "STOP" in hint["messages"][0]["text"] and world.shipment(0)["status"] != "RTO_CONFIRMED" and view["state"] == "awaiting_confirmation"
              and last_said(view) == "confirm_rto", (world.shipment(0)["status"], view["state"], last_said(view)))
        agent.receive(first, "haan")
        check("yes after the hint: the second yes answers the open question", world.shipment(0)["status"] == "RTO_CONFIRMED", world.shipment(0)["status"])

        second = world.start(1)
        agent.receive(second, "I never ordered this. Cancel it.")
        agent.receive(second, "do you confirm?")
        view = agent.conversation(second)
        check("an unclear message while we wait for a yes gets the question again, not the redirect",
              last_said(view) == "confirm_rto" and view["state"] == "awaiting_confirmation" and world.shipment(1)["status"] != "RTO_CONFIRMED", last_said(view))
        agent.receive(second, "Yes, correct")
        check("and the yes after it confirms", world.shipment(1)["status"] == "RTO_CONFIRMED")

        third = world.start(2)
        agent.receive(third, "cancel mat karo")
        view = agent.conversation(third)
        check("'cancel mat karo' does not offer a return", last_said(view) != "confirm_rto" and (view["pending"] or {}).get("kind") != "rto", (last_said(view), view["pending"]))
        agent.receive(third, "Yes, correct")
        check("and a yes after it writes nothing", world.shipment(2)["status"] != "RTO_CONFIRMED" and world.shipment(2)["next_attempt"] is None)

        fourth = world.start(3)
        agent.receive(fourth, "Please come tomorrow evening")
        agent.receive(fourth, "ok 👎")
        check("a thumbs down books nothing", world.shipment(3)["next_attempt"] is None)
        agent.receive(fourth, "Please come tomorrow morning")
        agent.receive(fourth, "ok ha ha")
        check("a laugh books nothing", world.shipment(3)["next_attempt"] is None and agent.conversation(fourth)["state"] == "awaiting_confirmation")
        agent.receive(fourth, "Yes, correct")
        check("the plain yes then books the newest proposal", world.shipment(3)["next_attempt"] == {"date": "2026-12-22", "slot": "morning"}, world.shipment(3)["next_attempt"])

        fifth = world.start(4)
        agent.receive(fifth, "Please come tomorrow evening")
        for _ in range(3):
            agent.receive(fifth, "hmm what")
        check("three unclear answers to the question still end at the desk", agent.conversation(fifth)["state"] == "needs_human" and world.shipment(4)["next_attempt"] is None,
              agent.conversation(fifth)["state"])

        sixth = world.start(5)
        agent.receive(sixth, "Please come tomorrow evening")
        world.clock.advance(3600)
        agent.tick()
        agent.receive(sixth, "Yes, correct")
        check("a reminder does not close the question: the yes after it books",
              world.shipment(5)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, world.shipment(5)["next_attempt"])
    finally:
        world.stop()


def check_brands_and_pages():
    events = [ndr_event(0), ndr_event(1), ndr_event(2, brand="boAt"), ndr_event(3, brand="Snitch")]
    world = World(events)
    try:
        poller = importlib.import_module("app.poller")
        result = poller.poll_new_ndrs(world.agent, world.tms_for_key("test-key"), "test-key", {"page": 1}, brands=("plum", "BOAT"))
        check("poller: only the pilot brands get a conversation", result.get("started") == 3 and result.get("other_brand") == 1, result)
        result = poller.poll_new_ndrs(world.agent, world.tms_for_key("test-key"), "test-key", {"page": 1})
        check("poller: without brands every NDR is taken", result.get("started") == 1 and result.get("other_brand") == 0, result)
    finally:
        world.stop()
    world = World(events)
    try:
        client = world.app(pilot_brands=("Plum",)).test_client()
        answer = client.post("/internal/poll", headers={"X-Internal-Token": TOKEN}).get_json(silent=True) or {}
        check("poll endpoint: the pilot_brands setting is used", answer.get("started") == 2 and answer.get("other_brand") == 2, answer)
        bare = dict(ndr_event(9, name=""), ndr_id="NDRN00001", awb="DLVN000001")
        made = world.agent.start_with_ndr(bare, "test-key")["conversation_id"]
        client.post("/console/login", data={"password": PASSWORD})
        page = client.get("/console/list?q=%20DLVE000000%20").get_data(as_text=True)
        check("pages: q with spaces around an AWB still finds it", "/console/c/" in page and "Asha Kumar" in page)
        page = client.get("/console/list").get_data(as_text=True)
        check("pages: a conversation without a name shows its AWB in the list", "DLVN000001" in page)
        page = client.get("/console/c/" + made).get_data(as_text=True)
        title = re.search(r"<title>(.*?)</title>", page, re.S)
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
        check("pages: and in the title and the heading of its page",
              title is not None and "DLVN000001" in title.group(1) and heading is not None and "DLVN000001" in heading.group(1),
              (title.group(1).strip() if title else None, heading.group(1).strip()[:60] if heading else None))
    finally:
        world.stop()
    check("settings: PILOT_BRANDS is read and listed", "PILOT_BRANDS" in read("app/main.py") and "PILOT_BRANDS" in read(".env.example"))


def check_limits():
    for path, limit in LIMITS.items():
        count = len(read(path).splitlines())
        check("%s has at most %d lines" % (path, limit), count <= limit, count)
    check("agent.py has the one method that asks to confirm", "def _ask_to_confirm(self, row, pending)" in read("app/agent.py"))


def earlier_piece(path):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=2400)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    earlier_piece("ai/p5/check.py")  # it runs the checks of p4 (with p2 and p3) and of p6
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 285 tests in total", found is not None and int(found.group(1)) >= 285, found.group(1) if found else None)


def main():
    guarded("limits", check_limits)
    guarded("database", check_database)
    guarded("understand", check_understand)
    guarded("open question", check_open_question)
    guarded("brands and pages", check_brands_and_pages)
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
