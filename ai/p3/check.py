#!/usr/bin/env python3
"""Pass/fail checks for piece P3 (the web API).

It drives the Flask app through its test client, with the agent wired to the
fake TMS. The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import ast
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
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)
PASSWORD = "desk-pass-1"
TOKEN = "sched-token-1"
LIMITS = {"app/web.py": 340, "app/metrics.py": 100, "app/poller.py": 110, "app/main.py": 110, "app/agent.py": 560}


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


def ndr_event(index, reason_code="CUSTOMER_NOT_REACHABLE", language="en"):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": "Plum", "reason_code": reason_code,
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": "98%08d" % index, "preferred_language": language},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def build_world(count):
    """A fake TMS with `count` NDR events, and an agent wired to it with a hand-moved clock."""
    fake_module = importlib.import_module("tests.fake_tms")
    tms = importlib.import_module("app.tms_client")
    agent_module = importlib.import_module("app.agent")
    database_module = importlib.import_module("app.db")
    fake = fake_module.FakeTms(ndr_events=[ndr_event(index) for index in range(count)], today=lambda: MONDAY)
    base = fake.start()
    limiter = tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
    clock = Clock(START)

    def tms_for_key(api_key):
        return tms.TmsClient(api_key, base_url=base, limiter=limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    agent = agent_module.Agent(database_module.Database("sqlite:///:memory:"), tms_for_key, now=clock.now)
    return fake, agent, clock


def make_client(agent, **overrides):
    settings = {"eval_hooks": True, "console_password": PASSWORD, "secret_key": "check-secret-key",
                "internal_token": TOKEN, "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 1}
    settings.update(overrides)
    return importlib.import_module("app.web").create_app(agent, settings).test_client()


def body(response):
    return response.get_json(silent=True)


def code(response):
    answer = body(response)
    return answer.get("error", {}).get("code") if isinstance(answer, dict) else None


def is_error(response, status, error_code):
    return response.status_code == status and code(response) == error_code


def count_events(fake, awb, event):
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry["event"] == event])


def check_hooks():
    fake, agent, clock = build_world(6)
    try:
        off = make_client(agent, eval_hooks=False)
        start = {"awb": "DLVE000000", "tms_api_key": "test-key"}
        check("hooks off: start answers 404", off.post("/api/eval/conversations", json=start).status_code == 404)
        check("hooks off: message answers 404", off.post("/api/eval/conversations/c0000000000000000/messages", json={"text": "hi"}).status_code == 404)
        client = make_client(agent)
        response = client.get("/healthz")
        check("GET /healthz answers 200 {ok: true}", response.status_code == 200 and body(response) == {"ok": True}, body(response))
        response = client.post("/api/eval/conversations", json=start)
        answer = body(response)
        shaped = (response.status_code == 200 and isinstance(answer, dict) and set(answer) == {"conversation_id", "messages"}
                  and len(answer["messages"]) >= 1 and all(set(message) == {"text"} for message in answer["messages"]))
        check("start hook: 200 with exactly conversation_id and messages [{text}]", shaped, answer)
        conversation_id = answer["conversation_id"]
        path = "/api/eval/conversations/%s/messages" % conversation_id
        response = client.post(path, json={"text": "Please come tomorrow evening"})
        answer = body(response)
        shaped = (response.status_code == 200 and isinstance(answer, dict) and set(answer) == {"messages"}
                  and len(answer["messages"]) >= 1 and all(set(message) == {"text"} for message in answer["messages"]))
        check("message hook: 200 with exactly messages [{text}]", shaped, answer)
        client.post(path, json={"text": "Yes, correct"})
        check("message hook: the TMS write is done when the hook answers",
              fake.shipment("DLVE000000")["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
              and count_events(fake, "DLVE000000", "REATTEMPT_SCHEDULED") == 1, fake.shipment("DLVE000000")["next_attempt"])
        check("start hook: a missing awb is 400 BAD_REQUEST", is_error(client.post("/api/eval/conversations", json={"tms_api_key": "test-key"}), 400, "BAD_REQUEST"))
        check("start hook: an empty key is 400 BAD_REQUEST", is_error(client.post("/api/eval/conversations", json={"awb": "DLVE000001", "tms_api_key": ""}), 400, "BAD_REQUEST"))
        check("start hook: a body that is not JSON is 400 BAD_REQUEST",
              is_error(client.post("/api/eval/conversations", data="hello", content_type="text/plain"), 400, "BAD_REQUEST"))
        check("start hook: a JSON list is 400 BAD_REQUEST", is_error(client.post("/api/eval/conversations", json=["a"]), 400, "BAD_REQUEST"))
        check("start hook: an unknown AWB is 404 NDR_NOT_FOUND",
              is_error(client.post("/api/eval/conversations", json={"awb": "NOSUCHAWB", "tms_api_key": "test-key"}), 404, "NDR_NOT_FOUND"))
        check("start hook: a wrong TMS key is 401 TMS_UNAUTHORIZED",
              is_error(client.post("/api/eval/conversations", json={"awb": "DLVE000001", "tms_api_key": "wrong-key"}), 401, "TMS_UNAUTHORIZED"))
        check("message hook: an unknown conversation is 404 CONVERSATION_NOT_FOUND",
              is_error(client.post("/api/eval/conversations/c0000000000000000/messages", json={"text": "hi"}), 404, "CONVERSATION_NOT_FOUND"))
        check("message hook: an empty text is 400 BAD_REQUEST", is_error(client.post(path, json={"text": ""}), 400, "BAD_REQUEST"))
        fake.fail_next(40)
        response = client.post("/api/eval/conversations", json={"awb": "DLVE000002", "tms_api_key": "test-key"})
        fake.fail_next(0)
        check("start hook: a TMS that is down is 502 TMS_UNAVAILABLE", is_error(response, 502, "TMS_UNAVAILABLE"), (response.status_code, body(response)))
    finally:
        fake.stop()


def check_console_and_chat():
    fake, agent, clock = build_world(8)
    try:
        ids = [agent.start("DLVE%06d" % index, "test-key")["conversation_id"] for index in range(4)]
        first, second, third, fourth = ids
        clock.advance(600)
        agent.receive(first, "Please come tomorrow evening")
        agent.receive(first, "Yes, correct")
        clock.advance(600)
        agent.receive(third, "You people are useless idiots, stop wasting my time")
        clock.advance(600)
        agent.receive(second, "I never ordered this. Cancel it.")
        agent.receive(second, "Yes, correct")
        client = make_client(agent)

        for method, path in (("get", "/api/console/conversations"), ("get", "/api/console/metrics"),
                             ("get", "/api/console/conversations/" + first), ("post", "/api/console/conversations/%s/takeover" % first),
                             ("post", "/api/console/test-ndr")):
            response = getattr(client, method)(path)
            check("console without login: %s %s is 401 UNAUTHORIZED" % (method.upper(), path.replace(first, "<id>")), is_error(response, 401, "UNAUTHORIZED"), response.status_code)
        check("login with a wrong password is 401 UNAUTHORIZED", is_error(client.post("/api/console/login", json={"password": "nope"}), 401, "UNAUTHORIZED"))
        response = client.post("/api/console/login", json={"password": PASSWORD})
        cookie = response.headers.get("Set-Cookie", "")
        check("login with the right password is 200 and sets an HttpOnly cookie", response.status_code == 200 and "httponly" in cookie.lower(), cookie[:80])

        metrics = body(client.get("/api/console/metrics"))
        wanted = {"conversations": 4, "contacted": 4, "resolved": 3, "rescued": 1, "rescued_percent": 25.0, "needs_human": 0, "median_minutes_to_resolve": 20.0}
        wrong = {key: metrics.get(key) for key in wanted if metrics.get(key) != wanted[key]} if isinstance(metrics, dict) else metrics
        check("metrics: 4 conversations, 3 resolved, 1 rescued (25.0%), median 20.0 minutes", not wrong, wrong)
        check("metrics: by_outcome and by_state", isinstance(metrics, dict)
              and {key: metrics.get("by_outcome", {}).get(key) for key in ("reattempt", "rto", "closed_abuse")} == {"reattempt": 1, "rto": 1, "closed_abuse": 1}
              and {key: metrics.get("by_state", {}).get(key) for key in ("resolved", "closed", "open")} == {"resolved": 2, "closed": 1, "open": 1},
              (metrics.get("by_outcome"), metrics.get("by_state")) if isinstance(metrics, dict) else metrics)

        listed = body(client.get("/api/console/conversations"))
        check("list: all four conversations", isinstance(listed, dict) and len(listed.get("conversations", [])) == 4, listed)
        resolved = body(client.get("/api/console/conversations?state=resolved"))
        check("list: the state filter works", sorted(row["id"] for row in resolved["conversations"]) == sorted([first, second]), resolved)
        response = client.get("/api/console/conversations/" + first)
        view = body(response)
        check("view: messages, events and the chat link",
              response.status_code == 200 and view.get("chat_url") == "/chat/" + first and len(view.get("messages", [])) >= 4 and len(view.get("events", [])) >= 4, view)
        check("view: no API key in the answer", "test-key" not in response.get_data(as_text=True) and "tms_api_key" not in response.get_data(as_text=True))
        check("view: an unknown id is 404", client.get("/api/console/conversations/c0000000000000000").status_code == 404)

        response = client.post("/api/console/conversations/%s/takeover" % fourth)
        check("takeover: 200 {state: human}", response.status_code == 200 and body(response) == {"state": "human"}, body(response))
        response = client.post("/api/console/conversations/%s/messages" % fourth, json={"text": "Hello from the desk"})
        senders = [message["sender"] for message in agent.conversation(fourth)["messages"]]
        check("a desk message is stored with sender human", response.status_code == 200 and "human" in senders, senders)
        response = client.post("/api/console/conversations/%s/handback" % fourth)
        check("handback: 200 {state: open}", response.status_code == 200 and body(response) == {"state": "open"}, body(response))

        response = client.get("/api/chat/" + first)
        chat = body(response)
        check("chat: GET gives brand, state and the messages with their senders",
              response.status_code == 200 and chat.get("brand") == "Plum" and chat.get("state") == "resolved"
              and {"agent", "customer"} <= {message["sender"] for message in chat["messages"]}
              and all({"sender", "text", "at"} <= set(message) for message in chat["messages"]), chat)
        check("chat: an unknown id is 404 CONVERSATION_NOT_FOUND", is_error(client.get("/api/chat/c0000000000000000"), 404, "CONVERSATION_NOT_FOUND"))
        response = client.post("/api/chat/%s/messages" % fourth, json={"text": "tomorrow morning"})
        answer = body(response)
        check("chat: POST gives the agent's replies", response.status_code == 200 and len(answer.get("messages", [])) == 1 and set(answer["messages"][0]) == {"text"}, answer)
        check("chat: a text over 1000 characters is 400 BAD_REQUEST", is_error(client.post("/api/chat/%s/messages" % fourth, json={"text": "x" * 1001}), 400, "BAD_REQUEST"))
        check("chat: an empty text is 400 BAD_REQUEST", is_error(client.post("/api/chat/%s/messages" % fourth, json={"text": ""}), 400, "BAD_REQUEST"))

        response = client.post("/api/console/test-ndr", json={"reason_code": "ADDRESS_ISSUE", "language": "ta", "customer_name": "New Person"})
        made = body(response)
        check("test-ndr: 201 with conversation_id, a DLVS awb and the chat link",
              response.status_code == 201 and str(made.get("awb", "")).startswith("DLVS") and made.get("chat_url") == "/chat/" + str(made.get("conversation_id")), made)
        check("test-ndr: the conversation exists", body(client.get("/api/console/metrics")).get("conversations") == 5)
        no_key = make_client(agent, demo_tms_api_key=None)
        no_key.post("/api/console/login", json={"password": PASSWORD})
        check("test-ndr without a demo key is 400 NO_DEMO_KEY",
              is_error(no_key.post("/api/console/test-ndr", json={"reason_code": "ADDRESS_ISSUE", "language": "ta", "customer_name": "New Person"}), 400, "NO_DEMO_KEY"))
        check("poll without a demo key is 400 NO_DEMO_KEY", is_error(no_key.post("/internal/poll", headers={"X-Internal-Token": TOKEN}), 400, "NO_DEMO_KEY"))
        check("logout: 200", client.post("/api/console/logout").status_code == 200)
        check("after logout the console is closed again", is_error(client.get("/api/console/conversations"), 401, "UNAUTHORIZED"))
    finally:
        fake.stop()


def check_scheduler_endpoints():
    fake, agent, clock = build_world(120)
    try:
        client = make_client(agent)
        check("tick without a token is 403 FORBIDDEN", is_error(client.post("/internal/tick"), 403, "FORBIDDEN"))
        check("tick with a wrong token is 403 FORBIDDEN", is_error(client.post("/internal/tick", headers={"X-Internal-Token": "nope"}), 403, "FORBIDDEN"))
        check("poll without a token is 403 FORBIDDEN", is_error(client.post("/internal/poll"), 403, "FORBIDDEN"))
        headers = {"X-Internal-Token": TOKEN}
        response = client.post("/internal/tick", headers=headers)
        answer = body(response)
        check("tick: 200 with reminders and handed_to_ops",
              response.status_code == 200 and isinstance(answer.get("reminders"), int) and isinstance(answer.get("handed_to_ops"), int), answer)
        fake.fail_next(40)
        response = client.post("/internal/poll", headers=headers)
        fake.fail_next(0)
        answer = body(response)
        check("poll: a TMS error ends the poll quietly with an error field",
              response.status_code == 200 and answer.get("started") == 0 and answer.get("error") not in (None, ""), answer)
        response = client.post("/internal/poll", headers=headers)
        answer = body(response)
        check("poll: the first poll starts exactly poll_max_new conversations",
              response.status_code == 200 and answer.get("started") == 20 and answer.get("seen", 0) >= 20, answer)
        total = answer.get("started", 0)
        for _ in range(14):
            total += body(client.post("/internal/poll", headers=headers)).get("started", 0)
        count = len(agent.list_conversations(limit=1000))
        check("poll: after enough polls every NDR has exactly one conversation", total == 120 and count == 120, (total, count))
        check("poll: a later poll starts nothing new", body(client.post("/internal/poll", headers=headers)).get("started") == 0)
        clock.advance(1801)
        answer = body(client.post("/internal/tick", headers=headers))
        check("tick: after 30 minutes of silence every open conversation gets its one reminder", answer.get("reminders") == 120, answer)
    finally:
        fake.stop()


def check_no_secrets_in_logs():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    fake, agent, clock = build_world(3)
    try:
        client = make_client(agent)
        started = body(client.post("/api/eval/conversations", json={"awb": "DLVE000000", "tms_api_key": "test-key"}))
        client.post("/api/eval/conversations/%s/messages" % started["conversation_id"], json={"text": "My address is Flat 9, Rose Villa, near City Mall, pincode 560038"})
        client.post("/api/console/login", json={"password": PASSWORD})
        client.post("/api/console/login", json={"password": "wrong-pass-9"})
        client.post("/internal/tick", headers={"X-Internal-Token": TOKEN})
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
        fake.stop()
    logged = stream.getvalue()
    leaked = [secret for secret in ("test-key", PASSWORD, "wrong-pass-9", TOKEN, "Asha", "Rose Villa", "Old Temple Road") if secret in logged]
    check("no key, password, token, name or address in any log line", not leaked, leaked)


def check_main_module():
    env = dict(os.environ, DATABASE_URL="sqlite:///:memory:", CONSOLE_PASSWORD="x1", SECRET_KEY="x2", INTERNAL_TOKEN="x3")
    run = subprocess.run([sys.executable, "-c", "import app.main as main; print(type(main.app).__name__)"], capture_output=True, text=True, env=env, timeout=60)
    check("app.main builds a Flask app from the environment", run.returncode == 0 and "Flask" in run.stdout, (run.stdout + run.stderr)[-400:])
    env.pop("CONSOLE_PASSWORD")
    run = subprocess.run([sys.executable, "-c", "import app.main"], capture_output=True, text=True, env=env, timeout=60)
    check("app.main refuses to start without CONSOLE_PASSWORD and names it", run.returncode != 0 and "CONSOLE_PASSWORD" in run.stderr, run.stderr[-300:])
    names = ("DATABASE_URL", "TMS_BASE_URL", "EVAL_HOOKS", "CONSOLE_PASSWORD", "SECRET_KEY", "INTERNAL_TOKEN", "DEMO_TMS_API_KEY",
             "POLL_MAX_NEW", "POLL_MAX_PAGES", "REMINDER_AFTER_SECONDS", "HANDOFF_AFTER_SECONDS", "OPS_CONTACT")
    example = open(".env.example", encoding="utf-8").read() if os.path.isfile(".env.example") else ""
    check(".env.example lists every variable", all(name in example for name in names), [name for name in names if name not in example])
    wanted = open("requirements.txt", encoding="utf-8").read().lower() if os.path.isfile("requirements.txt") else ""
    check("requirements.txt has flask, gunicorn and psycopg", all(name in wanted for name in ("flask", "gunicorn", "psycopg")), wanted)


def check_static():
    for name in ("tests/test_web.py", "tests/test_metrics.py", "tests/test_poller.py"):
        check("file exists: " + name, os.path.isfile(name))
    for path, limit in LIMITS.items():
        if not os.path.isfile(path):
            check("file exists: " + path, False)
            continue
        source = open(path, encoding="utf-8").read()
        check("%s has at most %d lines" % (path, limit), len(source.splitlines()) <= limit, len(source.splitlines()))
        tree = ast.parse(source)
        allowed = set(sys.stdlib_module_names) | {"app", "tests", "flask"}
        foreign = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                foreign |= {alias.name.split(".")[0] for alias in node.names} - allowed
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                foreign |= {node.module.split(".")[0]} - allowed
        check(path + " imports only the standard library and flask", not foreign, sorted(foreign))
        check(path + " has no async code", not any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree)))
        too_long = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
        check(path + " keeps every function to 40 lines", not too_long, too_long)
        bare = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
        check(path + " gives every class and function a docstring", not bare, bare)


def check_earlier_pieces_and_tests():
    run = subprocess.run([sys.executable, "ai/p2/check.py"], capture_output=True, text=True, timeout=600)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    expected = [line for line in failed if line.startswith("FAIL app/agent.py has at most 520 lines")]
    check("piece P2 still passes its own checks (only its 520-line cap on agent.py may fail)",
          "CHECK:" in run.stdout and len(failed) == len(expected), failed[:5])
    started = time.time()
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=300)
    elapsed = time.time() - started
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    count = int(found.group(1)) if found else 0
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 85 tests in total", count >= 85, count)
    check("unit tests: the run takes under 60 seconds", elapsed < 60, round(elapsed, 1))


def main():
    guarded("static checks", check_static)
    for name in ("flask", "app.web", "app.metrics", "app.poller"):
        try:
            importlib.import_module(name)
        except Exception as error:
            print("FAIL import " + name + " :: " + repr(error))
            print("CHECK: FAIL")
            return 1
    guarded("test hooks", check_hooks)
    guarded("console and chat", check_console_and_chat)
    guarded("scheduler endpoints", check_scheduler_endpoints)
    guarded("logs", check_no_secrets_in_logs)
    guarded("main module", check_main_module)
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
