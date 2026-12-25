#!/usr/bin/env python3
"""Pass/fail checks for piece P4 (the LLM helper and the eval harness).

No real LLM call is made: the checks use a fake `post` function and a fake
classifier. The last line printed is CHECK: PASS or CHECK: FAIL.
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

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)
LLM_KEY = "sk-check-llm-KEY-1"
GOOD_TEXT = '{"intent": "reattempt", "day_offset": 1, "weekday": null, "day_of_month": null, "slot": "evening"}'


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


class FakeClassifier:
    """Stands in for the LLM: records what it was asked and gives scripted answers."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, masked_text, context):
        self.calls.append((masked_text, dict(context)))
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


def llm_answer(intent, day_offset=None, slot=None):
    return {"intent": intent, "day_offset": day_offset, "weekday": None, "day_of_month": None, "slot": slot,
            "input_tokens": 100, "output_tokens": 20}


def api_answer(text, usage=True, thinking_first=False):
    blocks = [{"type": "text", "text": text}]
    if thinking_first:
        blocks.insert(0, {"type": "thinking", "thinking": "let me see"})
    answer = {"content": blocks}
    if usage:
        answer["usage"] = {"input_tokens": 321, "output_tokens": 12}
    return answer


def build_world():
    """A fake TMS with 8 NDRs, a database, a client factory and a clock."""
    fake_module = importlib.import_module("tests.fake_tms")
    tms = importlib.import_module("app.tms_client")
    events = [{
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": "98%08d" % index, "preferred_language": "en"},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    } for index in range(8)]
    fake = fake_module.FakeTms(ndr_events=events, today=lambda: MONDAY)
    base = fake.start()
    limiter = tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
    clock = Clock(START)

    def tms_for_key(api_key):
        return tms.TmsClient(api_key, base_url=base, limiter=limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    database = importlib.import_module("app.db").Database("sqlite:///:memory:")
    return fake, database, tms_for_key, clock


def count_events(fake, awb, event):
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry["event"] == event])


def check_llm_module():
    llm = importlib.import_module("app.llm")
    check("llm: the constants hold the documented URL, version, model and prices",
          (llm.API_URL, llm.API_VERSION, llm.DEFAULT_MODEL, llm.USD_PER_MILLION_INPUT, llm.USD_PER_MILLION_OUTPUT)
          == ("https://api.anthropic.com/v1/messages", "2026-10-21", "claude-haiku-5-5", 0.10, 0.50))
    context = {"reason_code": "CUSTOMER_NOT_REACHABLE", "state": "open", "pending_kind": None}
    body = llm.build_request("please come [NUMBER] later", context)
    check("llm: the request names the model, asks for low effort and leaves room for the answer",
          body.get("model") == "claude-haiku-5-5" and body.get("output_config") == {"effort": "low"} and body.get("max_tokens", 0) >= 256, body.get("output_config"))
    check("llm: the request has no temperature, top_p, top_k or thinking field",
          not any(name in body for name in ("temperature", "top_p", "top_k", "thinking")), sorted(body))
    messages = json.dumps(body.get("messages"))
    check("llm: one user message that holds the masked text and the reason code",
          body["messages"][0]["role"] == "user" and "please come [NUMBER] later" in messages and "CUSTOMER_NOT_REACHABLE" in messages)
    system = body.get("system", "")
    check("llm: the system prompt explains every allowed intent and asks for JSON",
          isinstance(system, str) and len(system) > 300 and all(intent in system for intent in llm.ALLOWED_INTENTS) and "JSON" in system)

    wanted = {"intent": "reattempt", "day_offset": 1, "weekday": None, "day_of_month": None, "slot": "evening", "input_tokens": 321, "output_tokens": 12}
    check("llm: parse_answer reads plain JSON and the token counts", llm.parse_answer(api_answer(GOOD_TEXT)) == wanted, llm.parse_answer(api_answer(GOOD_TEXT)))
    check("llm: parse_answer skips a thinking block", llm.parse_answer(api_answer(GOOD_TEXT, thinking_first=True)) == wanted)
    check("llm: parse_answer reads JSON inside a code fence", llm.parse_answer(api_answer("```json\n" + GOOD_TEXT + "\n```")) == wanted)
    parsed = llm.parse_answer(api_answer(GOOD_TEXT, usage=False))
    check("llm: missing usage counts are 0", parsed is not None and (parsed["input_tokens"], parsed["output_tokens"]) == (0, 0), parsed)
    bad = (
        ("text that is not JSON", api_answer("I think they want tomorrow")),
        ("an intent that is not allowed", api_answer(GOOD_TEXT.replace("reattempt", "address"))),
        ("a day_offset out of range", api_answer(GOOD_TEXT.replace('"day_offset": 1', '"day_offset": 7'))),
        ("a slot that does not exist", api_answer(GOOD_TEXT.replace("evening", "night"))),
        ("no text block", {"content": [{"type": "thinking", "thinking": "hm"}]}),
        ("a JSON list", api_answer("[1, 2]")),
        ("an answer that is not a dict", None),
    )
    for name, answer in bad:
        check("llm: parse_answer gives None for " + name, llm.parse_answer(answer) is None, llm.parse_answer(answer))
    check("llm: cost_usd uses the two prices", abs(llm.cost_usd(1000000, 1000000) - 0.60) < 1e-9 and abs(llm.cost_usd(100, 20) - 0.00002) < 1e-12)

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    calls = []

    def good_post(url, headers, body, timeout_seconds):
        calls.append((url, {name.lower(): value for name, value in headers.items()}, body))
        return 200, api_answer(GOOD_TEXT)

    def failing_post(url, headers, body, timeout_seconds):
        return 500, {"type": "error", "error": {"type": "api_error", "message": "boom"}}

    def raising_post(url, headers, body, timeout_seconds):
        raise OSError("network down")

    try:
        result = llm.make_classifier(LLM_KEY, post=good_post)("someone will be home later SECRET-TEXT-1", context)
        check("llm: classify returns the parsed answer", isinstance(result, dict) and result.get("intent") == "reattempt", result)
        url, headers, body = calls[0]
        check("llm: classify posts to the API with the key, the version and JSON",
              url == llm.API_URL and headers.get("x-api-key") == LLM_KEY and headers.get("anthropic-version") == "2026-10-21"
              and "application/json" in headers.get("content-type", ""), headers)
        check("llm: a status other than 200 gives None", llm.make_classifier(LLM_KEY, post=failing_post)("x", context) is None)
        check("llm: an exception from post gives None and is not raised", llm.make_classifier(LLM_KEY, post=raising_post)("x", context) is None)
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    logged = stream.getvalue()
    check("llm: no key and no message text in any log line", LLM_KEY not in logged and "SECRET-TEXT-1" not in logged, logged[:200])


def check_conflict_flag():
    understand = importlib.import_module("app.understand").understand
    check("understand: every answer has the conflict key", "conflict" in understand("hello"), sorted(understand("hello")))
    for text, wanted in (
        ("do not cancel, come tomorrow evening", True), ("Nahi chahiye, kal subah bhej do", True),
        ("Please come tomorrow evening", False), ("I never ordered this. Cancel it.", False), ("Send me a UPI link, I will pay now", False),
    ):
        check("understand: conflict is %s for %r" % (wanted, text), understand(text).get("conflict") is wanted, understand(text).get("conflict"))


def check_agent_with_llm():
    fake, database, tms_for_key, clock = build_world()
    agent_module = importlib.import_module("app.agent")
    try:
        asked = FakeClassifier([llm_answer("reattempt", 1, "evening"), None, llm_answer("opt_out"), llm_answer("reattempt", 1, "evening")])
        agent = agent_module.Agent(database, tms_for_key, now=clock.now, classify=asked)

        conversation_id = agent.start("DLVE000000", "test-key")["conversation_id"]
        agent.receive(conversation_id, "I am Asha Kumar, call me on 9876543210, someone will be home after office time next day")
        check("agent: the LLM is asked when the rules find nothing", len(asked.calls) == 1, len(asked.calls))
        masked, context = asked.calls[0] if asked.calls else ("", {})
        check("agent: the text sent to the LLM holds no phone number and no name",
              "9876543210" not in masked and "Asha" not in masked and "Kumar" not in masked and "office" in masked, masked)
        check("agent: the context has reason_code, state and pending_kind", {"reason_code", "state", "pending_kind"} <= set(context), context)
        check("agent: the LLM's intent leads to the usual confirmation, not to a booking",
              agent.conversation(conversation_id)["state"] == "awaiting_confirmation" and count_events(fake, "DLVE000000", "REATTEMPT_SCHEDULED") == 0)
        agent.receive(conversation_id, "Yes, correct")
        check("agent: after the yes the LLM's day and slot are booked, and the yes needed no LLM call",
              fake.shipment("DLVE000000")["next_attempt"] == {"date": "2026-12-22", "slot": "evening"} and len(asked.calls) == 1, fake.shipment("DLVE000000")["next_attempt"])
        kinds = [event["kind"] for event in agent.conversation(conversation_id)["events"]]
        check("agent: the timeline has LLM_USED", "LLM_USED" in kinds, kinds)

        conversation_id = agent.start("DLVE000001", "test-key")["conversation_id"]
        answer = agent.receive(conversation_id, "what is the cricket score")
        check("agent: when the LLM gives nothing the rules decide (one redirect, nothing written)",
              len(asked.calls) == 2 and len(answer["messages"]) == 1 and agent.conversation(conversation_id)["state"] == "open")

        conversation_id = agent.start("DLVE000002", "test-key")["conversation_id"]
        agent.receive(conversation_id, "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, pincode 560038")
        agent.receive(conversation_id, "it is the tall white building")
        check("agent: an address message and an answer during an address draft never reach the LLM", len(asked.calls) == 2, len(asked.calls))

        conversation_id = agent.start("DLVE000003", "test-key")["conversation_id"]
        agent.receive(conversation_id, "enough, leave me alone")
        check("agent: an opt-out found by the LLM opts the customer out",
              len(asked.calls) == 3 and fake.shipment("DLVE000003")["opted_out"] is True and agent.conversation(conversation_id)["state"] == "opted_out")

        conversation_id = agent.start("DLVE000004", "test-key")["conversation_id"]
        agent.receive(conversation_id, "do not cancel, come tomorrow evening")
        agent.receive(conversation_id, "yes")
        shipment = fake.shipment("DLVE000004")
        check("agent: a conflict of the rules is settled by the LLM (re-attempt booked, no RTO)",
              len(asked.calls) == 4 and shipment["next_attempt"] == {"date": "2026-12-22", "slot": "evening"} and shipment["status"] == "REATTEMPT_SCHEDULED",
              (len(asked.calls), shipment["status"], shipment["next_attempt"]))

        broken = FakeClassifier([RuntimeError("boom")])
        other = agent_module.Agent(database, tms_for_key, now=clock.now, classify=broken)
        conversation_id = other.start("DLVE000005", "test-key")["conversation_id"]
        answer = other.receive(conversation_id, "what is the cricket score")
        check("agent: a classifier that raises is treated like no answer", len(broken.calls) == 1 and len(answer["messages"]) == 1, answer)

        metrics = importlib.import_module("app.metrics").compute_metrics(database, usd_inr=90.0)
        check("metrics: llm_calls counts every call, failed ones too", metrics.get("llm_calls") == 5, metrics.get("llm_calls"))
        check("metrics: llm_cost_usd is the sum of the call costs", abs((metrics.get("llm_cost_usd") or 0) - 0.00006) < 1e-9, metrics.get("llm_cost_usd"))
        check("metrics: cost_inr_per_rescued is cost times rate over rescued", abs((metrics.get("cost_inr_per_rescued") or 0) - 0.0027) < 1e-9, metrics.get("cost_inr_per_rescued"))
    finally:
        fake.stop()
    fake, database, tms_for_key, clock = build_world()
    fake.stop()
    database.create_schema()
    empty = importlib.import_module("app.metrics").compute_metrics(database)
    check("metrics: with nothing rescued the cost per rescued shipment is None", empty.get("cost_inr_per_rescued") is None and empty.get("llm_calls") == 0, empty)


def check_eval_script():
    run = subprocess.run([sys.executable, "eval/run_eval.py", "--pack", "pack"], capture_output=True, text=True, timeout=600)
    lines = [line for line in run.stdout.splitlines() if line.strip()]
    found = re.fullmatch(r"overall: (\d+(?:\.\d+)?)%", lines[-1].strip()) if lines else None
    check("eval: run_eval.py exits 0 and ends with 'overall: <number>%'", run.returncode == 0 and found is not None, (run.returncode, lines[-3:], run.stderr[-300:]))
    check("eval: the overall accuracy is at least 97%", found is not None and float(found.group(1)) >= 97.0, lines[-1:] )
    text = run.stdout.lower()
    check("eval: the report shows the actions, the languages, the LLM calls and the cost per rescued shipment",
          all(word in text for word in ("reattempt", "address_update", "hinglish", "llm calls", "per rescued")), text[-400:])


def check_static():
    for path, limit in (("app/llm.py", 220), ("eval/run_eval.py", 230)):
        if not os.path.isfile(path):
            check("file exists: " + path, False)
            continue
        source = open(path, encoding="utf-8").read()
        check("%s has at most %d lines" % (path, limit), len(source.splitlines()) <= limit, len(source.splitlines()))
        tree = ast.parse(source)
        allowed = set(sys.stdlib_module_names) | {"app", "tests"}
        foreign = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                foreign |= {alias.name.split(".")[0] for alias in node.names} - allowed
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                foreign |= {node.module.split(".")[0]} - allowed
        check(path + " imports only the standard library", not foreign, sorted(foreign))
        too_long = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
        check(path + " keeps every function to 40 lines", not too_long, too_long)
        bare = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
        check(path + " gives every class and function a docstring", not bare, bare)
    check("file exists: tests/test_llm.py", os.path.isfile("tests/test_llm.py"))
    example = open(".env.example", encoding="utf-8").read() if os.path.isfile(".env.example") else ""
    check(".env.example lists ANTHROPIC_API_KEY, LLM_MODEL and USD_INR", all(name in example for name in ("ANTHROPIC_API_KEY", "LLM_MODEL", "USD_INR")))
    env = dict(os.environ, DATABASE_URL="sqlite:///:memory:", CONSOLE_PASSWORD="x1", SECRET_KEY="x2", INTERNAL_TOKEN="x3", ANTHROPIC_API_KEY="sk-not-real")
    run = subprocess.run([sys.executable, "-c", "import app.main as main; print(type(main.app).__name__)"], capture_output=True, text=True, env=env, timeout=60)
    check("app.main still builds the app when ANTHROPIC_API_KEY is set (and makes no call at import)", run.returncode == 0 and "Flask" in run.stdout, (run.stdout + run.stderr)[-300:])


def earlier_piece(path):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=1200)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    earlier_piece("ai/p2/check.py")
    earlier_piece("ai/p3/check.py")
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=300)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    count = int(found.group(1)) if found else 0
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 120 tests in total", count >= 120, count)


def main():
    guarded("static checks", check_static)
    for name in ("app.llm", "app.agent", "app.metrics", "app.understand"):
        try:
            importlib.import_module(name)
        except Exception as error:
            print("FAIL import " + name + " :: " + repr(error))
            print("CHECK: FAIL")
            return 1
    guarded("llm module", check_llm_module)
    guarded("conflict flag", check_conflict_flag)
    guarded("agent with llm", check_agent_with_llm)
    guarded("eval script", check_eval_script)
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
