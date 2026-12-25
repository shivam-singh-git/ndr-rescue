#!/usr/bin/env python3
"""Pass/fail checks for piece P8 (the clock inside the service, and three gaps from the last review).

No real LLM and no real TMS. The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import datetime
import importlib
import io
import logging
import os
import re
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)
PASSWORD = "desk-pass-1"
TOKEN = "sched-token-1"
LIMITS = {"app/clock.py": 80, "app/agent.py": 790, "app/understand.py": 455, "app/web.py": 365, "app/main.py": 135}
KEEP = ("cancel nahi karna", "cancel na karo", "please never cancel", "do not cancel", "cancel mat karo", "रद्द न करें", "रद्द नहीं करना",
        "कैंसिल मत करो", "ரத்து செய்ய வேண்டாம்", "ரத்து செய்யாதீர்கள்", "ரத்து வேண்டாம்")
YES = ("yes 🙏", "ok 👍", "haan 😊", "ok done 👍🏽", "Yes, correct 👏", "ok ✅", "👍", "Yes, correct", "Haan sahi hai", "ஆம், சரி")
NOT_YES = ("ok ❓", "ok 🚫", "ok 🤔", "yes ⛔", "haan 😡", "ok 👎")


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


class FakeTime:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment


def ndr_event(index):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": "98%08d" % index, "preferred_language": "en"},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


class World:
    """A fake TMS, one database, a clock and an agent."""

    def __init__(self, count=5):
        self.tms = importlib.import_module("app.tms_client")
        self.fake = importlib.import_module("tests.fake_tms").FakeTms(ndr_events=[ndr_event(index) for index in range(count)], today=lambda: MONDAY)
        self.base = self.fake.start()
        self.limiter = self.tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
        self.time = FakeTime(START)
        self.database = importlib.import_module("app.db").Database("sqlite:///:memory:")
        self.agent = importlib.import_module("app.agent").Agent(self.database, self.tms_for_key, now=self.time.now)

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
    said = [event["detail"] for event in view["events"] if event["kind"] == "AGENT_MESSAGE"]
    return said[-1] if said else None


def boom():
    raise RuntimeError("customer Asha said secret things")


def check_clock():
    module = importlib.import_module("app.clock")
    calls = []
    clock = module.Clock(lambda: calls.append("tick"), lambda: calls.append("poll"), seconds=60, sleep=lambda seconds: None)
    check("clock: run_once calls tick, then poll", clock.run_once() == {"tick": "ok", "poll": "ok"} and calls == ["tick", "poll"], calls)
    check("clock: without a poll function the answer says off", module.Clock(lambda: None, None).run_once() == {"tick": "ok", "poll": "off"})
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        calls.clear()
        result = module.Clock(boom, lambda: calls.append("poll")).run_once()
        check("clock: a failing tick does not stop the poll", result == {"tick": "failed", "poll": "ok"} and calls == ["poll"], result)
        result = module.Clock(lambda: calls.append("tick"), boom).run_once()
        check("clock: a failing poll is reported and not raised", result == {"tick": "ok", "poll": "failed"}, result)
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    logged = stream.getvalue()
    check("clock: a failure is logged by its type only", "RuntimeError" in logged and "Asha" not in logged and "secret" not in logged, logged[:200])

    slept, ticks = [], []
    holder = {}

    def fake_sleep(seconds):
        slept.append(seconds)
        if len(slept) >= 4:
            holder["clock"].stop()

    holder["clock"] = module.Clock(lambda: ticks.append(1), None, seconds=7, sleep=fake_sleep)
    holder["clock"].run_forever()
    check("clock: run_forever sleeps, runs, and ends after stop", slept[:3] == [7, 7, 7] and 3 <= len(ticks) <= 4, (slept, len(ticks)))

    release = threading.Event()
    waiting = module.Clock(lambda: None, None, seconds=1, sleep=lambda seconds: release.wait(5))
    before = len([thread for thread in threading.enumerate() if thread.name == "ndr-clock"])
    check("clock: start returns the clock", waiting.start() is waiting)
    waiting.start()
    mine = [thread for thread in threading.enumerate() if thread.name == "ndr-clock"]
    check("clock: start twice gives one daemon thread", len(mine) == before + 1 and all(thread.daemon for thread in mine), len(mine))
    waiting.stop()
    release.set()


def check_wiring():
    world = World()
    try:
        app = world.app()
        check("wiring: the clock is off unless the setting asks for it", app.extensions.get("ndr_clock") is None)
        client = app.test_client()
        headers = {"X-Internal-Token": TOKEN}
        check("wiring: the two internal routes still answer",
              client.post("/internal/tick", headers=headers).status_code == 200 and client.post("/internal/poll", headers=headers).status_code == 200)
        on = world.app(internal_clock=True, clock_seconds=3600)
        clock = on.extensions.get("ndr_clock")
        check("wiring: with internal_clock the app holds a running clock with the wanted pause",
              clock is not None and getattr(clock, "seconds", None) == 3600, getattr(clock, "seconds", None))
        first = world.start(0) if not world.agent.list_conversations() else world.agent.list_conversations()[0]["id"]
        world.time.moment = START + datetime.timedelta(hours=1)
        result = clock.run_once() if clock is not None else {}
        said = last_said(world.agent.conversation(first))
        check("wiring: one turn of the clock sends the due reminder and polls", result == {"tick": "ok", "poll": "ok"} and said == "reminder", (result, said))
        if clock is not None:
            clock.stop()
        without = world.app(internal_clock=True, demo_tms_api_key=None).extensions.get("ndr_clock")
        check("wiring: without a demo key the clock has no poll", without is not None and without.run_once().get("poll") == "off")
        if without is not None:
            without.stop()
    finally:
        world.stop()
    env = dict(os.environ, DATABASE_URL="sqlite:///:memory:", CONSOLE_PASSWORD="pw-1", SECRET_KEY="secret-1", INTERNAL_TOKEN="token-1",
               INTERNAL_CLOCK="1", CLOCK_SECONDS="90")
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("DEMO_TMS_API_KEY", None)
    code = "import app.main as main\nclock = main.app.extensions.get('ndr_clock')\nprint(clock is not None, getattr(clock, 'seconds', None))\n"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    check("main: INTERNAL_CLOCK=1 and CLOCK_SECONDS=90 start the clock", run.stdout.split() == ["True", "90"], (run.stdout + run.stderr)[-300:])
    example = read(".env.example")
    check(".env.example lists INTERNAL_CLOCK and CLOCK_SECONDS", "INTERNAL_CLOCK" in example and "CLOCK_SECONDS" in example)


def check_gaps():
    understand = importlib.import_module("app.understand").understand
    for text in KEEP:
        got = understand(text)
        check("understand: %r is never a return" % text, got["intent"] != "rto" and got["conflict"] is True, (got["intent"], got["conflict"]))
    for text in YES:
        check("understand: yes for %r" % text, understand(text)["intent"] == "yes", understand(text)["intent"])
    for text in NOT_YES:
        check("understand: not a yes: %r" % text, understand(text)["intent"] != "yes", understand(text)["intent"])
    check("understand: a stop with a folded-hands emoji is still an opt_out", understand("please stop 🙏")["intent"] == "opt_out")
    world = World()
    try:
        agent = world.agent
        first = world.start(0)
        agent.receive(first, "I never ordered this. Cancel it.")
        agent.receive(first, "do not cancel")
        view = agent.conversation(first)
        check("'do not cancel' drops the waiting return", (view["pending"] or {}).get("kind") != "rto" and last_said(view) == "ask_again", (view["pending"], last_said(view)))
        agent.receive(first, "Yes, correct")
        check("and a yes after it writes nothing", world.shipment(0)["status"] != "RTO_CONFIRMED", world.shipment(0)["status"])

        second = world.start(1)
        agent.receive(second, "I never ordered this. Cancel it.")
        agent.receive(second, "ரத்து செய்ய வேண்டாம்")
        agent.receive(second, "ஆம், சரி")
        check("the same in Tamil", world.shipment(1)["status"] != "RTO_CONFIRMED", world.shipment(1)["status"])

        third = world.start(2)
        agent.receive(third, "I never ordered this. Cancel it.")
        agent.send_as_human(third, "Shall we call you?")
        agent.receive(third, "yes")
        view = agent.conversation(third)
        check("a yes after a desk message gets the question again and writes nothing",
              world.shipment(2)["status"] != "RTO_CONFIRMED" and last_said(view) == "confirm_rto", (world.shipment(2)["status"], last_said(view)))
        agent.receive(third, "yes")
        check("and the yes to that question confirms", world.shipment(2)["status"] == "RTO_CONFIRMED", world.shipment(2)["status"])

        fourth = world.start(3)
        agent.receive(fourth, "Please come tomorrow evening")
        agent.receive(fourth, "ok ❓")
        check("a yes-word with a question emoji books nothing", world.shipment(3)["next_attempt"] is None)
        agent.receive(fourth, "ok 👍")
        check("a yes-word with a thumbs up books", world.shipment(3)["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}, world.shipment(3)["next_attempt"])
    finally:
        world.stop()


def check_limits():
    for path, limit in LIMITS.items():
        count = len(read(path).splitlines()) if os.path.isfile(path) else 10 ** 6
        check("%s has at most %d lines" % (path, limit), count <= limit, count)
    check("file exists: tests/test_clock.py", os.path.isfile("tests/test_clock.py"))


def earlier_piece(path):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=2400)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    earlier_piece("ai/p7/check.py")  # it runs p5, which runs p4 (with p2 and p3) and p6
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 301 tests in total", found is not None and int(found.group(1)) >= 301, found.group(1) if found else None)


def main():
    guarded("limits", check_limits)
    if not os.path.isfile("app/clock.py"):
        print("CHECK: FAIL")
        return 1
    guarded("clock", check_clock)
    guarded("wiring", check_wiring)
    guarded("gaps", check_gaps)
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
