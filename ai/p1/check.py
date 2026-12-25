#!/usr/bin/env python3
"""Pass/fail checks for piece P1 (the TMS client and the fake TMS).

Standard library only. The client is tested against a small scripted HTTP
server that lives in this file, so the checks do not lean on the fake TMS
that the piece itself delivers. The fake TMS gets its own checks.

The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import ast
import datetime
import http.server
import importlib
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
API_KEY = "sk-check-SECRET-123"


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


def near(value, target, tolerance=0.01):
    return abs(value - target) <= tolerance


def ok(body, status=200):
    return {"status": status, "body": body}


def err(status, code, message="x", headers=None):
    return {"status": status, "body": {"error": {"code": code, "message": message}}, "headers": headers or {}}


class FakeTime:
    """A clock that only moves when someone sleeps."""

    def __init__(self):
        self.now_value = 1000.0
        self.sleeps = []

    def now(self):
        return self.now_value

    def sleep(self, seconds):
        if len(self.sleeps) > 5000:
            raise RuntimeError("the code under test keeps sleeping without making progress (a wait of zero seconds in a loop?)")
        self.sleeps.append(float(seconds))
        self.now_value += max(0.0, float(seconds))

    def waits(self):
        return [seconds for seconds in self.sleeps if seconds > 0]


class SpyLimiter:
    """Counts acquire calls and never waits."""

    def __init__(self):
        self.calls = []

    def acquire(self, low_priority=False):
        self.calls.append(bool(low_priority))
        return 0.0


class ScriptedServer:
    """Answers each request with the next scripted reply and records what arrived.

    A reply is a dict: {"status", "body", "headers" (optional), "delay" (optional seconds)}.
    """

    def __init__(self, replies):
        self.replies = list(replies)
        self.received = []
        self.lock = threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = raw.decode("utf-8", "replace")
                with outer.lock:
                    outer.received.append({
                        "method": self.command,
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": body,
                    })
                    if outer.replies:
                        reply = outer.replies.pop(0)
                    else:
                        reply = err(599, "UNSCRIPTED", "the check scripted no reply for this request")
                if reply.get("delay"):
                    time.sleep(reply["delay"])
                payload = json.dumps(reply.get("body")).encode("utf-8")
                try:
                    self.send_response(reply["status"])
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    for key, value in (reply.get("headers") or {}).items():
                        self.send_header(key, value)
                    self.end_headers()
                    self.wfile.write(payload)
                except OSError:
                    pass  # the client gave up waiting; that is what the timeout check wants

            do_GET = serve
            do_POST = serve

        class QuietServer(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def with_server(replies, body):
    """Run body(server) against a fresh scripted server, then stop it."""
    server = ScriptedServer(replies)
    try:
        body(server)
    finally:
        server.stop()


def make_client(module, url, fake_time, **overrides):
    """A client wired to the fake clock, with a limiter that never blocks unless one is passed."""
    limiter = overrides.pop("limiter", None)
    if limiter is None:
        limiter = module.RateLimiter(limit=1000, window_seconds=60.0, reserve=0, clock=fake_time.now, sleep=fake_time.sleep)
    settings = {
        "base_url": url, "limiter": limiter, "max_attempts": 5, "timeout_seconds": 5.0,
        "sleep": fake_time.sleep, "random_fraction": lambda: 1.0,
    }
    settings.update(overrides)
    return module.TmsClient(API_KEY, **settings)


def raised_by(function, *arguments, **keywords):
    """Call the function and return the exception it raised, or None."""
    try:
        function(*arguments, **keywords)
    except Exception as error:
        return error
    return None


def query_of(path):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)


# ---------------------------------------------------------------- static checks

def check_static():
    for name in ("app/__init__.py", "tests/__init__.py", "tests/test_tms_client.py"):
        check("file exists: " + name, os.path.isfile(name))
    for path, limit in (("app/tms_client.py", 300), ("tests/fake_tms.py", 340)):
        if not os.path.isfile(path):
            check("file exists: " + path, False)
            continue
        source = open(path, encoding="utf-8").read()
        line_count = len(source.splitlines())
        check("%s has at most %d lines" % (path, limit), line_count <= limit, line_count)
        tree = ast.parse(source)
        allowed = set(sys.stdlib_module_names) | {"app", "tests"}
        foreign = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                foreign |= {alias.name.split(".")[0] for alias in node.names} - allowed
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                foreign |= {node.module.split(".")[0]} - allowed
        check(path + " imports only the standard library", not foreign, sorted(foreign))
        is_async = any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree))
        check(path + " has no async code", not is_async)
        too_long = [node.name for node in ast.walk(tree)
                    if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
        check(path + " keeps every function to 40 lines", not too_long, too_long)
        if path == "app/tms_client.py":
            bare = [node.name for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
            check(path + " gives every class and function a docstring", not bare, bare)
            direct = [node.lineno for node in ast.walk(tree)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and isinstance(node.func.value, ast.Name) and node.func.value.id == "time"
                      and node.func.attr in ("sleep", "time")]
            check(path + " never calls time.sleep() or time.time() directly", not direct, direct)


def check_interface(module):
    for name in ("DEFAULT_BASE_URL", "TmsError", "RateLimiter", "limiter_for", "shipment_matches", "TmsClient"):
        check("tms_client has " + name, hasattr(module, name))
    methods = ("request", "get_ndr", "iter_ndr", "get_shipment", "check_pincode", "schedule_reattempt",
               "update_address", "set_prepaid", "confirm_rto", "opt_out", "register_webhook", "create_test_ndr")
    for name in methods:
        check("TmsClient has " + name, callable(getattr(module.TmsClient, name, None)))
    error = module.TmsError("boom", status=422, code="SUNDAY", retryable=False)
    check("TmsError keeps status, code, retryable",
          (error.status, error.code, error.retryable) == (422, "SUNDAY", False) and isinstance(error, Exception))


# ---------------------------------------------------------------- client behaviour

def check_retry_then_success(module):
    def body(server):
        clock = FakeTime()
        result = make_client(module, server.url, clock).request("GET", "/v1/shipments/A1")
        check("retry: returns the body after two 500s", result == {"awb": "A1"}, result)
        check("retry: exactly three requests", len(server.received) == 3, len(server.received))
        waits = clock.waits()
        check("retry: waits 0.5 then 1.0 when random_fraction is 1.0",
              len(waits) == 2 and near(waits[0], 0.5) and near(waits[1], 1.0), waits)
        headers = server.received[0]["headers"]
        check("request carries Authorization: Bearer <key>", headers.get("authorization") == "Bearer " + API_KEY)
        check("request carries Accept: application/json", "application/json" in headers.get("accept", ""))
    with_server([err(500, "INTERNAL"), err(500, "INTERNAL"), ok({"awb": "A1"})], body)


def check_gives_up(module):
    def body(server):
        clock = FakeTime()
        error = raised_by(make_client(module, server.url, clock).request, "GET", "/v1/shipments/A1")
        check("give up: raises TmsError", isinstance(error, module.TmsError), error)
        check("give up: retryable is True and status is 500",
              getattr(error, "retryable", None) is True and getattr(error, "status", None) == 500, error)
        check("give up: exactly five requests", len(server.received) == 5, len(server.received))
        waits = clock.waits()
        check("give up: waits 0.5, 1, 2, 4 and none after the last attempt",
              len(waits) == 4 and all(near(a, b) for a, b in zip(waits, (0.5, 1.0, 2.0, 4.0))), waits)
    with_server([err(500, "INTERNAL")] * 5 + [ok({"late": True})], body)


def check_no_retry_on_422(module):
    def body(server):
        clock = FakeTime()
        client = make_client(module, server.url, clock)
        payload = {"date": "2026-12-27", "slot": "evening", "note": "n"}
        error = raised_by(client.request, "POST", "/v1/shipments/A1/reattempt", payload, idempotency_key="k1")
        check("422: raises TmsError with status 422 and code SUNDAY",
              isinstance(error, module.TmsError) and error.status == 422 and error.code == "SUNDAY", error)
        check("422: retryable is False", getattr(error, "retryable", None) is False)
        check("422: one request and no waiting", len(server.received) == 1 and not clock.waits(),
              (len(server.received), clock.waits()))
    with_server([err(422, "SUNDAY", "No deliveries on Sunday"), ok({})], body)


def check_429(module):
    def with_header(server):
        clock = FakeTime()
        result = make_client(module, server.url, clock).request("GET", "/v1/pincodes/600020")
        waits = clock.waits()
        check("429: succeeds on the next try", result == {"fine": True}, result)
        check("429: waits for Retry-After (8 seconds)", len(waits) == 1 and 8.0 <= waits[0] <= 9.0, waits)
    with_server([err(429, "RATE_LIMITED", "Too many requests", {"Retry-After": "8"}), ok({"fine": True})], with_header)

    def without_header(server):
        clock = FakeTime()
        make_client(module, server.url, clock).request("GET", "/v1/pincodes/600020")
        waits = clock.waits()
        check("429 without Retry-After: waits 2 seconds", len(waits) == 1 and near(waits[0], 2.0, 0.2), waits)
    with_server([err(429, "RATE_LIMITED"), ok({"fine": True})], without_header)


def check_logging(module):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("tms")
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)

    def body(server):
        client = make_client(module, server.url, FakeTime())
        client.request("GET", "/v1/shipments/A1")
        raised_by(client.request, "POST", "/v1/shipments/A1/reattempt",
                  {"date": "2026-12-26", "slot": "night", "note": "SECRET-NOTE-XYZ"}, idempotency_key="k1")
    try:
        with_server([err(500, "INTERNAL"), ok({"awb": "A1", "marker": "SECRET-ANSWER-XYZ"}), err(422, "BAD_SLOT")], body)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
    text = stream.getvalue()
    check("log: one line per attempt on logger 'tms'", len(text.strip().splitlines()) >= 3 and "/v1/shipments/A1" in text, text[:300])
    check("log: never contains the API key", API_KEY not in text)
    check("log: never contains request or response bodies", "SECRET-NOTE-XYZ" not in text and "SECRET-ANSWER-XYZ" not in text)


def check_write_needs_key(module):
    def body(server):
        client = make_client(module, server.url, FakeTime())
        for key in (None, ""):
            error = raised_by(client.schedule_reattempt, "A1", "2026-12-26", "evening", "n", key)
            check("write without a key (%r) raises ValueError" % (key,), isinstance(error, ValueError), error)
        error = raised_by(client.request, "POST", "/v1/shipments/A1/opt-out", {})
        check("request(): a shipment POST without a key raises ValueError", isinstance(error, ValueError), error)
        check("write without a key sends nothing", len(server.received) == 0, len(server.received))
    with_server([ok({})] * 3, body)


def check_lost_response(module):
    landed = {"awb": "A1", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "evening"}}

    def body(server):
        client = make_client(module, server.url, FakeTime())
        result = client.schedule_reattempt("A1", "2026-12-26", "evening", "call first", "k-77")
        check("lost response: the write returns the stored answer", isinstance(result, dict) and result.get("status") == "REATTEMPT_SCHEDULED", result)
        keys = [request["headers"].get("idempotency-key") for request in server.received]
        check("lost response: both tries carry the same Idempotency-Key", keys == ["k-77", "k-77"], keys)
        first = server.received[0]
        check("reattempt: POST /v1/shipments/A1/reattempt", (first["method"], first["path"]) == ("POST", "/v1/shipments/A1/reattempt"), first["path"])
        check("reattempt: body is date, slot, note", first["body"] == {"date": "2026-12-26", "slot": "evening", "note": "call first"}, first["body"])
        check("reattempt: Content-Type is application/json", "application/json" in first["headers"].get("content-type", ""))
    with_server([err(500, "INTERNAL"), ok(landed)], body)


def check_verify_by_read(module):
    landed = {"awb": "A1", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "evening"}, "opted_out": False}

    def lands(server):
        client = make_client(module, server.url, FakeTime())
        result = client.schedule_reattempt("A1", "2026-12-26", "evening", "n", "k-88")
        check("verify read: a landed write returns the shipment", isinstance(result, dict) and result.get("status") == "REATTEMPT_SCHEDULED", result)
        shape = [(request["method"], request["path"]) for request in server.received]
        check("verify read: five POSTs, then one GET of the shipment",
              shape == [("POST", "/v1/shipments/A1/reattempt")] * 5 + [("GET", "/v1/shipments/A1")], shape)
    with_server([err(500, "INTERNAL")] * 5 + [ok(landed)], lands)

    def not_landed(server):
        client = make_client(module, server.url, FakeTime())
        error = raised_by(client.schedule_reattempt, "A1", "2026-12-26", "evening", "n", "k-89")
        check("verify read: a write that did not land raises a retryable TmsError",
              isinstance(error, module.TmsError) and error.retryable is True, error)
    with_server([err(500, "INTERNAL")] * 5 + [ok({"awb": "A1", "status": "NDR", "next_attempt": None})], not_landed)

    def refused(server):
        client = make_client(module, server.url, FakeTime())
        error = raised_by(client.schedule_reattempt, "A1", "2026-12-26", "evening", "n", "k-90")
        check("a 409 on a write is raised as it is, with its code",
              isinstance(error, module.TmsError) and error.status == 409 and error.code == "OPTED_OUT" and error.retryable is False, error)
        check("a 409 on a write triggers no verify read", len(server.received) == 1, len(server.received))
    with_server([err(409, "OPTED_OUT", "Customer opted out of messages"), ok(landed)], refused)


def check_pagination(module):
    pages = [
        ok({"data": [{"awb": "a"}, {"awb": "b"}], "page": 1, "per_page": 50, "total": 3, "next_page": 2}),
        ok({"data": [{"awb": "c"}], "page": 2, "per_page": 50, "total": 3, "next_page": 3}),
        ok({"data": [], "page": 3, "per_page": 50, "total": 3, "next_page": None}),
    ]

    def all_pages(server):
        spy = SpyLimiter()
        items = list(make_client(module, server.url, FakeTime(), limiter=spy).iter_ndr())
        check("iter_ndr: yields every item in order", [item.get("awb") for item in items] == ["a", "b", "c"], items)
        check("iter_ndr: stops when next_page is null (three requests)", len(server.received) == 3, len(server.received))
        queries = [query_of(request["path"]) for request in server.received]
        check("iter_ndr: asks pages 1, 2, 3 with status=open and per_page=50",
              [query.get("page") for query in queries] == [["1"], ["2"], ["3"]]
              and all(query.get("status") == ["open"] and query.get("per_page") == ["50"] for query in queries), queries)
        check("iter_ndr: is low priority by default, on every page", spy.calls == [True, True, True], spy.calls)
    with_server(pages, all_pages)

    def one_page(server):
        items = list(make_client(module, server.url, FakeTime()).iter_ndr(max_pages=1))
        check("iter_ndr(max_pages=1): one request, two items", len(server.received) == 1 and len(items) == 2, (len(server.received), len(items)))
    with_server(pages, one_page)


def check_small_wrappers(module):
    def ndr(server):
        client = make_client(module, server.url, FakeTime())
        check("get_ndr: unknown AWB gives None", client.get_ndr("NOPE") is None)
        check("get_ndr: known AWB gives the item", client.get_ndr("Z9") == {"awb": "Z9"})
        check("get_ndr: asks /v1/ndr?awb=Z9", server.received[1]["path"].startswith("/v1/ndr?") and query_of(server.received[1]["path"]).get("awb") == ["Z9"], server.received[1]["path"])
    empty = {"data": [], "page": 1, "per_page": 1, "total": 0, "next_page": None}
    with_server([ok(empty), ok({"data": [{"awb": "Z9"}], "page": 1, "per_page": 1, "total": 1, "next_page": None})], ndr)

    def pincode(server):
        client = make_client(module, server.url, FakeTime())
        answer = client.check_pincode("abcdef")
        check("check_pincode: a 404 becomes valid False, serviceable False",
              isinstance(answer, dict) and answer.get("valid") is False and answer.get("serviceable") is False, answer)
        good = {"pincode": "600020", "valid": True, "serviceable": True}
        check("check_pincode: a normal answer is returned as it is", client.check_pincode("600020") == good)
        check("check_pincode: asks /v1/pincodes/600020", server.received[1]["path"] == "/v1/pincodes/600020", server.received[1]["path"])
    with_server([err(404, "NOT_FOUND", "No such route"), ok({"pincode": "600020", "valid": True, "serviceable": True})], pincode)

    def writes(server):
        spy = SpyLimiter()
        client = make_client(module, server.url, FakeTime(), limiter=spy)
        client.update_address("A1", "Flat 1", "SBI ATM", None, "600020", "k1")
        client.update_address("A1", "Flat 1", "SBI ATM", "Chennai", "600020", "k2")
        client.set_prepaid("A1", "k3")
        client.confirm_rto("A1", "customer_refused", "k4")
        client.opt_out("A1", "k5")
        client.create_test_ndr("ADDRESS_ISSUE", "ta", "Test Person")
        client.register_webhook("https://example.test/hook")
        client.get_shipment("A 1")
        got = server.received
        check("update_address without city: body has no city", got[0]["body"] == {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600020"}, got[0]["body"])
        check("update_address with city: body has the city", got[1]["body"] == {"line1": "Flat 1", "landmark": "SBI ATM", "city": "Chennai", "pincode": "600020"}, got[1]["body"])
        check("update_address: POST /v1/shipments/A1/address", (got[0]["method"], got[0]["path"]) == ("POST", "/v1/shipments/A1/address"), got[0]["path"])
        check("set_prepaid: POST .../payment-mode {mode: prepaid}", (got[2]["path"], got[2]["body"]) == ("/v1/shipments/A1/payment-mode", {"mode": "prepaid"}), got[2])
        check("confirm_rto: POST .../rto {reason}", (got[3]["path"], got[3]["body"]) == ("/v1/shipments/A1/rto", {"reason": "customer_refused"}), got[3])
        check("opt_out: POST .../opt-out with an empty JSON object", (got[4]["path"], got[4]["body"]) == ("/v1/shipments/A1/opt-out", {}), got[4])
        keys = [request["headers"].get("idempotency-key") for request in got[:5]]
        check("every shipment write carries its Idempotency-Key", keys == ["k1", "k2", "k3", "k4", "k5"], keys)
        check("create_test_ndr: POST /v1/sandbox/ndr",
              (got[5]["method"], got[5]["path"]) == ("POST", "/v1/sandbox/ndr")
              and got[5]["body"] == {"reason_code": "ADDRESS_ISSUE", "language": "ta", "customer_name": "Test Person"}, got[5])
        check("register_webhook: POST /v1/webhooks {url}", (got[6]["path"], got[6]["body"]) == ("/v1/webhooks", {"url": "https://example.test/hook"}), got[6])
        check("get_shipment: the AWB is URL-quoted", got[7]["path"] == "/v1/shipments/A%201", got[7]["path"])
        check("the limiter is asked once per request, at normal priority", spy.calls == [False] * 8, spy.calls)
    with_server([ok({})] * 8, writes)

    def per_attempt(server):
        spy = SpyLimiter()
        make_client(module, server.url, FakeTime(), limiter=spy).request("GET", "/v1/shipments/A1")
        check("the limiter is asked before every attempt, retries included", spy.calls == [False, False], spy.calls)
    with_server([err(500, "INTERNAL"), ok({})], per_attempt)


def check_network_errors(module):
    def slow(server):
        client = make_client(module, server.url, FakeTime(), timeout_seconds=0.3, max_attempts=3)
        result = client.request("GET", "/v1/shipments/A1")
        check("timeout: the call is retried and then succeeds", result == {"fast": True}, result)
        check("timeout: two requests were sent", len(server.received) == 2, len(server.received))
    with_server([{"status": 200, "body": {"slow": True}, "delay": 1.2}, ok({"fast": True})], slow)

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    closed_port = holder.getsockname()[1]
    holder.close()
    clock = FakeTime()
    client = make_client(module, "http://127.0.0.1:%d" % closed_port, clock, max_attempts=3, timeout_seconds=1.0)
    error = raised_by(client.request, "GET", "/v1/shipments/A1")
    check("connection refused: TmsError with retryable True and status None",
          isinstance(error, module.TmsError) and error.retryable is True and error.status is None, error)
    check("connection refused: three attempts mean two waits", len(clock.waits()) == 2, clock.waits())


def check_limiter(module):
    clock = FakeTime()
    limiter = module.RateLimiter(limit=5, window_seconds=60.0, reserve=2, clock=clock.now, sleep=clock.sleep)
    first = [limiter.acquire() for _ in range(5)]
    check("limiter: five calls pass without waiting", all(wait == 0 for wait in first) and not clock.waits(), (first, clock.waits()))
    wait = limiter.acquire()
    check("limiter: the sixth call waits about 60 seconds and returns the wait",
          near(wait, 60.0, 0.6) and near(clock.now_value - 1000.0, 60.0, 0.6), (wait, clock.now_value))

    clock = FakeTime()
    limiter = module.RateLimiter(limit=5, window_seconds=60.0, reserve=0, clock=clock.now, sleep=clock.sleep)
    for _ in range(5):
        limiter.acquire()
        clock.now_value += 10.0  # calls at 0, 10, 20, 30, 40 seconds
    clock.now_value -= 9.0  # now 41 seconds after the first call
    wait = limiter.acquire()
    check("limiter: sliding window, the sixth call waits until the oldest call is 60 seconds old (19 s)", near(wait, 19.0, 0.6), wait)
    wait = limiter.acquire()
    check("limiter: sliding window, the next call waits for the next oldest (10 s)", near(wait, 10.0, 0.6), wait)

    clock = FakeTime()
    limiter = module.RateLimiter(limit=5, window_seconds=60.0, reserve=2, clock=clock.now, sleep=clock.sleep)
    for _ in range(3):
        limiter.acquire()
    check("limiter: a normal call still passes when 3 of 5 are used", limiter.acquire() == 0 and not clock.waits())
    clock = FakeTime()
    limiter = module.RateLimiter(limit=5, window_seconds=60.0, reserve=2, clock=clock.now, sleep=clock.sleep)
    for _ in range(3):
        limiter.acquire()
    wait = limiter.acquire(low_priority=True)
    check("limiter: a low-priority call waits once limit minus reserve is used", near(wait, 60.0, 0.6), wait)
    check("limiter: a normal call right after it passes at once", limiter.acquire() == 0)

    same = module.limiter_for("check-key-one")
    check("limiter_for: the same key gives the same limiter", same is module.limiter_for("check-key-one") and isinstance(same, module.RateLimiter))
    check("limiter_for: another key gives another limiter", same is not module.limiter_for("check-key-two"))


def check_shipment_matches(module):
    match = module.shipment_matches
    shipment = {
        "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "evening"},
        "address": {"line1": "Flat 1", "landmark": "SBI ATM", "city": "Chennai", "pincode": "600020"},
        "payment_mode": "PREPAID_PENDING", "opted_out": True,
    }
    check("shipment_matches reattempt: same date and slot", match(shipment, "reattempt", {"date": "2026-12-26", "slot": "evening", "note": "x"}) is True)
    check("shipment_matches reattempt: other slot", match(shipment, "reattempt", {"date": "2026-12-26", "slot": "morning"}) is False)
    check("shipment_matches address: same", match(shipment, "address", {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600020"}) is True)
    check("shipment_matches address: other pincode", match(shipment, "address", {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600021"}) is False)
    check("shipment_matches prepaid", match(shipment, "prepaid", {}) is True and match({"payment_mode": "COD"}, "prepaid", {}) is False)
    check("shipment_matches rto", match(shipment, "rto", {}) is False and match({"status": "RTO_CONFIRMED"}, "rto", {}) is True)
    check("shipment_matches opt_out", match(shipment, "opt_out", {}) is True and match({"opted_out": False}, "opt_out", {}) is False)
    kinds = ("reattempt", "address", "prepaid", "rto", "opt_out")
    check("shipment_matches: an empty shipment is False for every kind and never raises",
          all(match({}, kind, {"date": "d", "slot": "s", "line1": "l", "landmark": "m", "pincode": "p"}) is False for kind in kinds))


def check_amendments(module):
    """Checks added after the first verdict (see the amendments at the end of SPEC.md)."""
    match = module.shipment_matches
    shipment = {"address": {"line1": "Flat 1", "landmark": "SBI ATM", "city": "Chennai", "pincode": "600020"}}
    same = {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600020"}
    check("shipment_matches address: the same city matches", match(shipment, "address", dict(same, city="Chennai")) is True)
    check("shipment_matches address: another city does not match", match(shipment, "address", dict(same, city="Delhi")) is False)
    check("shipment_matches address: a city of None is not compared", match(shipment, "address", dict(same, city=None)) is True)

    old = {"awb": "A1", "status": "NDR", "address": {"line1": "Flat 1", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "600020"}}

    def city_only(server):
        client = make_client(module, server.url, FakeTime())
        error = raised_by(client.update_address, "A1", "Flat 1", "SBI ATM", "Chennai", "600020", "k-91")
        check("verify read: a city-only change that did not land is not reported as done",
              isinstance(error, module.TmsError) and error.retryable is True, error)
    with_server([err(500, "INTERNAL")] * 5 + [ok(old)], city_only)

    def keys(server):
        client = make_client(module, server.url, FakeTime())
        for key in ("bad key", "line\nbreak", "\u0915\u0941\u0902\u091c\u0940", "x" * 81):
            error = raised_by(client.schedule_reattempt, "A1", "2026-12-26", "evening", "n", key)
            check("an Idempotency-Key like %r raises ValueError" % key[:12], isinstance(error, ValueError), error)
        check("a bad Idempotency-Key sends nothing", len(server.received) == 0, len(server.received))
        client.schedule_reattempt("A1", "2026-12-26", "evening", "n", "conv_12:3-a.b")
        check("a key made of letters, digits and . _ : - is accepted", len(server.received) == 1, len(server.received))
    with_server([ok({"status": "REATTEMPT_SCHEDULED"})] * 2, keys)

    def capped(server):
        clock = FakeTime()
        make_client(module, server.url, clock).request("GET", "/v1/pincodes/600020")
        waits = clock.waits()
        check("429: Retry-After is capped at 30 seconds", len(waits) == 1 and 29.0 <= waits[0] <= 30.5, waits)
    with_server([err(429, "RATE_LIMITED", "x", {"Retry-After": "600"}), ok({"fine": True})], capped)


def ndr_status(base, awb):
    """The status field of the one NDR item of this AWB, as a list."""
    return [item.get("status") for item in http_call(base, "GET", "/v1/ndr?awb=" + awb)[2]["data"]]


def check_fake_amendments(fake, base):
    """Fake TMS checks added after the first verdict."""
    status, _, body = http_call(base, "GET", "/v1/shipments/DLVT000020")
    check("fake: a shipment read has no payment_link before prepaid", status == 200 and "payment_link" not in body, body)
    http_call(base, "POST", "/v1/shipments/DLVT000020/payment-mode", {"mode": "prepaid"}, idempotency_key="am-1")
    status, _, body = http_call(base, "GET", "/v1/shipments/DLVT000020")
    check("fake: a shipment read has the payment_link after prepaid",
          status == 200 and str(body.get("payment_link", "")).endswith("DLVT000020"), body)
    check("fake: the NDR stays open after a prepaid switch", ndr_status(base, "DLVT000020") == ["open"])

    status, _, body = http_call(base, "GET", "/v1/ndr?awb=DLVT000021")
    check("fake: ?awb= answers per_page 1, total 1 and an item with status open",
          status == 200 and body.get("per_page") == 1 and body.get("total") == 1
          and [item.get("status") for item in body["data"]] == ["open"], {key: value for key, value in body.items() if key != "data"})
    status, _, body = http_call(base, "GET", "/v1/ndr?awb=NOPE")
    check("fake: ?awb= for an unknown AWB answers per_page 1 and total 0",
          status == 200 and body.get("per_page") == 1 and body.get("total") == 0, body)

    open_before = http_call(base, "GET", "/v1/ndr?status=open&page=1&per_page=1")[2]["total"]
    closed_before = http_call(base, "GET", "/v1/ndr?status=closed&page=1&per_page=50")[2]["total"]
    good = {"date": "2026-12-26", "slot": "evening", "note": "n"}
    _, headers, _ = http_call(base, "POST", "/v1/shipments/DLVT000021/reattempt", good, idempotency_key="am-2")
    check("fake: a first write has no Idempotent-Replay header", "idempotent-replay" not in headers, headers)
    _, headers, _ = http_call(base, "POST", "/v1/shipments/DLVT000021/reattempt", good, idempotency_key="am-2")
    check("fake: a replayed write has Idempotent-Replay: true", headers.get("idempotent-replay") == "true", headers)
    check("fake: the NDR is closed after a re-attempt is booked", ndr_status(base, "DLVT000021") == ["closed"])
    open_after = http_call(base, "GET", "/v1/ndr?status=open&page=1&per_page=1")[2]["total"]
    status, _, body = http_call(base, "GET", "/v1/ndr?status=closed&page=1&per_page=50")
    check("fake: a closed NDR leaves the open list and joins the closed list",
          open_after == open_before - 1 and body["total"] == closed_before + 1
          and any(item["awb"] == "DLVT000021" for item in body["data"]), (open_before, open_after, closed_before, body["total"]))
    check("fake: items in the paged lists have no status field", all("status" not in item for item in body["data"]))

    http_call(base, "POST", "/v1/shipments/DLVT000022/rto", {"reason": "customer_refused"}, idempotency_key="am-3")
    check("fake: the NDR is closed after RTO", ndr_status(base, "DLVT000022") == ["closed"])
    http_call(base, "POST", "/v1/shipments/DLVT000023/address",
              {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600020"}, idempotency_key="am-4")
    check("fake: the NDR stays open after an address change", ndr_status(base, "DLVT000023") == ["open"])
    http_call(base, "POST", "/v1/shipments/DLVT000024/opt-out", {}, idempotency_key="am-5")
    check("fake: the NDR stays open after an opt-out", ndr_status(base, "DLVT000024") == ["open"])


# ---------------------------------------------------------------- the fake TMS

def http_call(base, method, path, body=None, key="test-key", idempotency_key=None):
    """One raw HTTP call. Returns (status, lower-cased headers, parsed body)."""
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status, raw, got = response.status, response.read().decode("utf-8"), response.headers
    except urllib.error.HTTPError as error:
        status, raw, got = error.code, error.read().decode("utf-8"), error.headers
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = raw
    return status, {name.lower(): value for name, value in got.items()}, parsed


def make_events(count):
    return [{
        "ndr_id": "NDRT%05d" % number, "awb": "DLVT%06d" % number, "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door",
        "attempt_no": 1, "attempted_at": "2026-12-25T05:00:00.000Z", "payment_mode": "COD", "cod_amount": 399,
        "customer": {"name": "Test Person", "phone": "9000000001", "preferred_language": "hi"},
        "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    } for number in range(count)]


def code_of(parsed):
    return parsed.get("error", {}).get("code") if isinstance(parsed, dict) else None


def count_events(fake, awb, event):
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry.get("event") == event])


def check_fake_reads(fake, base):
    status, _, body = http_call(base, "GET", "/v1/ndr?status=open&page=1&per_page=500")
    check("fake: page 1 has 50 items, per_page capped at 50, next_page 2",
          status == 200 and len(body["data"]) == 50 and body["per_page"] == 50 and body["total"] == 120 and body["next_page"] == 2,
          {key: value for key, value in body.items() if key != "data"} if isinstance(body, dict) else body)
    status, _, body = http_call(base, "GET", "/v1/ndr?status=open&page=3&per_page=50")
    check("fake: page 3 has 20 items and next_page null", status == 200 and len(body["data"]) == 20 and body["next_page"] is None)
    status, _, body = http_call(base, "GET", "/v1/ndr?status=closed&page=1&per_page=50")
    check("fake: status=closed is empty", status == 200 and body["data"] == [])
    status, _, body = http_call(base, "GET", "/v1/ndr?status=open&page=1&per_page=1", key="wrong")
    check("fake: a wrong key gives 401 UNAUTHORIZED", status == 401 and code_of(body) == "UNAUTHORIZED", (status, body))
    status, _, body = http_call(base, "GET", "/v1/ndr?awb=NOPE")
    check("fake: ?awb= for an unknown AWB gives 200 and an empty list", status == 200 and body["data"] == [], (status, body))
    status, _, body = http_call(base, "GET", "/v1/ndr?awb=DLVT000007")
    check("fake: ?awb= gives that one item", status == 200 and [item["awb"] for item in body["data"]] == ["DLVT000007"])
    status, _, body = http_call(base, "GET", "/v1/shipments/DLVT000007")
    check("fake: a fresh shipment has status NDR, one DELIVERY_FAILED event, no next attempt",
          status == 200 and body["status"] == "NDR" and body["next_attempt"] is None and body["opted_out"] is False
          and [entry["event"] for entry in body["timeline"]] == ["DELIVERY_FAILED"]
          and body["timeline"][0]["detail"] == "CUSTOMER_NOT_REACHABLE", body)
    status, _, body = http_call(base, "GET", "/v1/shipments/NOPE")
    check("fake: an unknown shipment gives 404 NOT_FOUND", status == 404 and code_of(body) == "NOT_FOUND", (status, body))
    answers = {pincode: http_call(base, "GET", "/v1/pincodes/" + pincode) for pincode in ("40002", "999999", "600020", "abcdef")}
    check("fake: pincode 40002 is not valid", answers["40002"][0] == 200 and answers["40002"][2].get("valid") is False, answers["40002"])
    check("fake: pincode 999999 is valid but not serviceable",
          answers["999999"][2].get("valid") is True and answers["999999"][2].get("serviceable") is False, answers["999999"])
    check("fake: pincode 600020 is serviceable", answers["600020"][2].get("serviceable") is True, answers["600020"])
    check("fake: pincode abcdef gives 404", answers["abcdef"][0] == 404, answers["abcdef"])


def check_fake_writes(fake, base):
    good = {"date": "2026-12-26", "slot": "evening", "note": "probe"}
    path = "/v1/shipments/DLVT000001/reattempt"
    status, _, body = http_call(base, "POST", path, good, idempotency_key="k1")
    check("fake: a re-attempt sets REATTEMPT_SCHEDULED and next_attempt",
          status == 200 and body.get("status") == "REATTEMPT_SCHEDULED" and body.get("next_attempt") == {"date": "2026-12-26", "slot": "evening"}, (status, body))
    check("fake: the write answer has the seven documented fields",
          isinstance(body, dict) and set(body) >= {"awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out"}, body)
    status, _, body = http_call(base, "POST", path, dict(good, slot="morning"), idempotency_key="k1")
    check("fake: a replayed key returns the first answer, even with another body",
          status == 200 and body.get("next_attempt") == {"date": "2026-12-26", "slot": "evening"}, (status, body))
    check("fake: a replayed key adds no second timeline event", count_events(fake, "DLVT000001", "REATTEMPT_SCHEDULED") == 1)
    http_call(base, "POST", path, good, idempotency_key="k2")
    check("fake: a new key books again (two events)", count_events(fake, "DLVT000001", "REATTEMPT_SCHEDULED") == 2)
    detail = [entry["detail"] for entry in fake.shipment("DLVT000001")["timeline"] if entry["event"] == "REATTEMPT_SCHEDULED"][0]
    check("fake: the event detail is '<date> <slot>: <note>'", detail == "2026-12-26 evening: probe", detail)
    for label, payload, code in (
        ("Sunday", dict(good, date="2026-12-27"), "SUNDAY"),
        ("4 days ahead", dict(good, date="2026-12-29"), "BAD_DATE"),
        ("yesterday", dict(good, date="2026-12-24"), "BAD_DATE"),
        ("bad slot", dict(good, slot="night"), "BAD_SLOT"),
    ):
        status, _, body = http_call(base, "POST", path, payload, idempotency_key="rule-" + code + label)
        check("fake: re-attempt %s gives 422 %s" % (label, code), status == 422 and code_of(body) == code, (status, body))

    address = {"line1": "Flat 1", "landmark": "SBI ATM", "pincode": "600020"}
    path = "/v1/shipments/DLVT000002/address"
    status, _, body = http_call(base, "POST", path, dict(address, pincode="999999"), idempotency_key="a1")
    check("fake: address with an unserved pincode gives 422 NOT_SERVICEABLE", status == 422 and code_of(body) == "NOT_SERVICEABLE", (status, body))
    status, _, body = http_call(base, "POST", path, dict(address, pincode="40002"), idempotency_key="a2")
    check("fake: address with 5 digits gives 422 BAD_PINCODE", status == 422 and code_of(body) == "BAD_PINCODE", (status, body))
    status, _, body = http_call(base, "POST", path, address, idempotency_key="a3")
    check("fake: address without city keeps the old city",
          status == 200 and body.get("address") == {"line1": "Flat 1", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "600020"}, (status, body))
    check("fake: address adds an ADDRESS_UPDATED event", count_events(fake, "DLVT000002", "ADDRESS_UPDATED") == 1)

    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000003/payment-mode", {"mode": "prepaid"}, idempotency_key="p1")
    check("fake: prepaid sets PREPAID_PENDING and a payment link",
          status == 200 and body.get("payment_mode") == "PREPAID_PENDING" and str(body.get("payment_link", "")).endswith("DLVT000003"), (status, body))
    check("fake: prepaid adds a PAYMENT_LINK_SENT event", count_events(fake, "DLVT000003", "PAYMENT_LINK_SENT") == 1)
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000003/payment-mode", {"mode": "cod"}, idempotency_key="p2")
    check("fake: another payment mode gives 422 BAD_MODE", status == 422 and code_of(body) == "BAD_MODE", (status, body))
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000004/rto", {"reason": "customer_refused"}, idempotency_key="r1")
    check("fake: rto sets RTO_CONFIRMED", status == 200 and body.get("status") == "RTO_CONFIRMED" and count_events(fake, "DLVT000004", "RTO_CONFIRMED") == 1, (status, body))
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000005/opt-out", {}, idempotency_key="o1")
    check("fake: opt-out sets opted_out", status == 200 and body.get("opted_out") is True and count_events(fake, "DLVT000005", "CUSTOMER_OPTED_OUT") == 1, (status, body))
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000005/reattempt", good, idempotency_key="o2")
    check("fake: a re-attempt after opt-out gives 409 OPTED_OUT", status == 409 and code_of(body) == "OPTED_OUT", (status, body))
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000005/opt-out", {}, idempotency_key="o3")
    check("fake: a second opt-out still gives 200", status == 200, (status, body))


def check_fake_switches(fake, base):
    good = {"date": "2026-12-26", "slot": "evening", "note": "probe"}
    fake.lose_response_next(1)
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000006/reattempt", good, idempotency_key="k9")
    check("fake: a lost response answers 500 INTERNAL", status == 500 and code_of(body) == "INTERNAL", (status, body))
    check("fake: a lost response was still applied", fake.shipment("DLVT000006")["status"] == "REATTEMPT_SCHEDULED")
    status, _, body = http_call(base, "POST", "/v1/shipments/DLVT000006/reattempt", good, idempotency_key="k9")
    check("fake: replaying the lost write gives 200 and still one event",
          status == 200 and count_events(fake, "DLVT000006", "REATTEMPT_SCHEDULED") == 1, (status, body))
    fake.fail_next(2)
    statuses = [http_call(base, "GET", "/v1/shipments/DLVT000007")[0] for _ in range(3)]
    check("fake: fail_next(2) gives 500, 500, then 200", statuses == [500, 500, 200], statuses)
    fake.fail_next(1)
    status, _, _ = http_call(base, "POST", "/v1/shipments/DLVT000008/reattempt", good, idempotency_key="k10")
    check("fake: a failed write is not applied", status == 500 and fake.shipment("DLVT000008")["status"] == "NDR", status)
    fake.rate_limit_next(1, retry_after=8)
    status, headers, body = http_call(base, "GET", "/v1/shipments/DLVT000007")
    check("fake: rate_limit_next gives 429 RATE_LIMITED with Retry-After: 8",
          status == 429 and code_of(body) == "RATE_LIMITED" and headers.get("retry-after") == "8", (status, headers.get("retry-after"), body))
    status, _, body = http_call(base, "POST", "/v1/sandbox/ndr", {"reason_code": "ADDRESS_ISSUE", "language": "ta", "customer_name": "New Person"})
    created = status == 201 and isinstance(body, dict) and str(body.get("awb", "")).startswith("DLVS")
    check("fake: sandbox ndr answers 201 with a DLVS AWB and the given language",
          created and body["customer"]["preferred_language"] == "ta" and body["reason_code"] == "ADDRESS_ISSUE", (status, body))
    if created:
        check("fake: the new NDR has a shipment", http_call(base, "GET", "/v1/shipments/" + body["awb"])[0] == 200)
    status, _, body = http_call(base, "POST", "/v1/webhooks", {"url": "https://example.test/hook"})
    check("fake: webhooks answers 201 with the url", status == 201 and isinstance(body, dict) and body.get("url") == "https://example.test/hook", (status, body))
    status, _, body = http_call(base, "GET", "/v1/nothing-here")
    check("fake: an unknown path gives 404 NOT_FOUND", status == 404 and code_of(body) == "NOT_FOUND", (status, body))
    logged = [entry for entry in fake.requests if isinstance(entry, dict) and entry.get("idempotency_key") == "k9"]
    check("fake: requests records method, path and idempotency_key",
          len(logged) == 2 and all(entry.get("method") == "POST" and "/reattempt" in entry.get("path", "") for entry in logged), logged)


def check_fake():
    fake_module = importlib.import_module("tests.fake_tms")
    check("FakeTms.API_KEY is 'test-key'", getattr(fake_module.FakeTms, "API_KEY", None) == "test-key")
    fake = fake_module.FakeTms(ndr_events=make_events(120), today=lambda: datetime.date(2026, 12, 25))
    base = fake.start()
    try:
        check("fake: start() returns a http://127.0.0.1:<port> URL", bool(re.fullmatch(r"http://127\.0\.0\.1:\d+", str(base))), base)
        guarded("fake reads", check_fake_reads, fake, base)
        guarded("fake writes", check_fake_writes, fake, base)
        guarded("fake switches", check_fake_switches, fake, base)
        guarded("fake amendments", check_fake_amendments, fake, base)
    finally:
        fake.stop()


def check_unit_tests():
    started = time.time()
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                         capture_output=True, text=True, timeout=180)
    elapsed = time.time() - started
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    count = int(found.group(1)) if found else 0
    check("unit tests: the run passes", run.returncode == 0, output[-600:])
    check("unit tests: at least 14 tests", count >= 14, count)
    check("unit tests: the run takes under 20 seconds", elapsed < 20, round(elapsed, 1))


def main():
    guarded("static checks", check_static)
    try:
        module = importlib.import_module("app.tms_client")
    except Exception as error:
        print("FAIL import app.tms_client :: " + repr(error))
        print("CHECK: FAIL")
        return 1
    groups = (
        ("interface", check_interface), ("retry then success", check_retry_then_success),
        ("give up", check_gives_up), ("no retry on 422", check_no_retry_on_422), ("429", check_429),
        ("logging", check_logging), ("write needs key", check_write_needs_key),
        ("lost response", check_lost_response), ("verify by read", check_verify_by_read),
        ("pagination", check_pagination), ("small wrappers", check_small_wrappers),
        ("network errors", check_network_errors), ("limiter", check_limiter),
        ("shipment_matches", check_shipment_matches), ("amendments", check_amendments),
    )
    for name, function in groups:
        guarded(name, function, module)
    guarded("fake tms", check_fake)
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
