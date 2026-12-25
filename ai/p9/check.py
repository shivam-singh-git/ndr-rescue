#!/usr/bin/env python3
"""Pass/fail checks for piece P9 (four gaps that the verifier of P8 found).

No real LLM and no real TMS. The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import importlib
import importlib.util
import os
import re
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
_SPEC = importlib.util.spec_from_file_location("p8check", os.path.join(ROOT, "ai", "p8", "check.py"))
p8 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(p8)
check, guarded, World, last_said, FAILURES = p8.check, p8.guarded, p8.World, p8.last_said, p8.FAILURES

LIMITS = {"app/agent.py": 800, "app/understand.py": 480}
CANCEL = "I never ordered this. Cancel it."
RETURNS = ("Cancel. Nahi chahiye", "cancel, nahi chahiye mujhe", "please cancel, nahi lena", "रद्द, नहीं चाहिए",
           "cancel nahi chahiye", "cancel nahi lena", "Maine order hi nahi kiya. Cancel karo", "मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", CANCEL)
KEEP = ("cancel nahi karna", "cancel na karo", "रद्द न करें", "रद्द नहीं करना", "order cancel nahi", "do not cancel", "please never cancel",
        "cancel mat karo", "कैंसिल मत करो", "ரத்து செய்ய வேண்டாம்", "ரத்து செய்யாதீர்கள்", "ரத்து வேண்டாம்", "Please do not cancel, I want it",
        "cancel na kijiye", "please cancel na kijiye", "maine cancel nahi kiya", "cancel nahi hona chahiye", "order cancel na ho", "cancel nahi krna",
        "cancel nahi bhai", "रद्द न कीजिए", "मैंने रद्द नहीं किया", "रद्द न हो", "रद्द ना कीजिए", "cancel nahin karna", "cancel naa karo", "cancel nhi karna",
        "Cancel? Nahi karna", "Cancel? Nahi", "cancel, mat karo", "Cancel. Mat karo", "order cancel, nahi karna", "रद्द, मत करो", "रद्द, नहीं करना",
        "रद्द नहीँ करना", "रद्द नहि करना", "रद्द नहिं करो", "रद्द नाही करो", "I do not want to cancel", "I don't want to cancel",
        "Cancel? Nahi bhejo", "cancel? nahi bhejna hai", "रद्द? नहीं भेजो", "कैंसिल नहीं करना", "cancel नहीं करना", "रद्द nahi karna",
        "no need to cancel", "I didn't cancel", "nahi cancel karna", "I will not. Cancel it", "cancel karna zaroori nahi", "why cancel? I never said that")
YES = ("Yes, correct…", "ठीक है।", "ok…", "haan 👍🏽", "“yes”", "ok.", "ஆம், சரி", "Haan sahi hai", "हाँ, सही है", "ok 👍")
NOT_YES = ("ok ⁉️", "ok ‼️", "ok ↔️", "ok #️⃣", "ok ◽", "ok ❓", "ok 🚫")


def check_understand():
    module = importlib.import_module("app.understand")
    for text in RETURNS:
        got = module.understand(text)
        check("understand: %r is a return without a conflict" % text, got["intent"] == "rto" and got["conflict"] is False, (got["intent"], got["conflict"]))
    for text in KEEP:
        got = module.understand(text)
        check("understand: %r keeps the order" % text, got["intent"] != "rto" and got["conflict"] is True, (got["intent"], got["conflict"]))
    for text in YES:
        check("understand: yes for %r" % text, module.understand(text)["intent"] == "yes", module.understand(text)["intent"])
    for text in NOT_YES:
        check("understand: %r is not a yes and may not confirm" % text,
              module.understand(text)["intent"] != "yes" and module.may_confirm(text) is False, (module.understand(text)["intent"], module.may_confirm(text)))


def kinds(view):
    return [event["kind"] for event in view["events"]]


def said_count(view):
    return len([kind for kind in kinds(view) if kind == "AGENT_MESSAGE"])


def pending_kind(view):
    return (view.get("pending") or {}).get("kind")


def flow_plain_return(world):
    agent, cid = world.agent, world.start(0)
    agent.receive(cid, CANCEL)
    agent.receive(cid, "Cancel. Nahi chahiye")
    check("a second plain 'cancel' keeps the return waiting", pending_kind(agent.conversation(cid)) == "rto", agent.conversation(cid)["pending"])
    agent.receive(cid, "Yes, correct")
    if world.shipment(0)["status"] != "RTO_CONFIRMED":
        agent.receive(cid, "Yes, correct")
    check("and a yes then confirms the return", world.shipment(0)["status"] == "RTO_CONFIRMED", world.shipment(0)["status"])


def flow_failed_write(world):
    agent, cid = world.agent, world.start(1)
    agent.receive(cid, CANCEL)
    world.fake.fail_next(60)
    agent.receive(cid, "Yes, correct")
    view = agent.conversation(cid)
    check("setup: a failed write leaves the conversation with the desk", view["state"] == "needs_human" and world.shipment(1)["status"] != "RTO_CONFIRMED", view["state"])
    before = said_count(view)
    agent.receive(cid, "cancel na kijiye")
    view = agent.conversation(cid)
    check("with the desk in charge the agent stays silent and records RETURN_WITHDRAWN",
          said_count(view) == before and "RETURN_WITHDRAWN" in kinds(view), (said_count(view) - before, kinds(view)[-3:]))
    world.fake.fail_next(0)
    try:
        agent.retry_write(cid)
    except Exception as error:  # refusing with an error is one allowed way to say "nothing to retry"
        print("     retry_write raised %s" % type(error).__name__)
    check("the retry button cannot write a return the customer took back", world.shipment(1)["status"] != "RTO_CONFIRMED", world.shipment(1)["status"])
    agent.receive(cid, "Yes, correct")
    check("and a yes after it writes nothing", world.shipment(1)["status"] != "RTO_CONFIRMED", world.shipment(1)["status"])


def flow_desk_took_over(world):
    agent, cid = world.agent, world.start(2)
    agent.receive(cid, CANCEL)
    agent.take_over(cid)
    before = said_count(agent.conversation(cid))
    agent.receive(cid, "cancel mat karo")
    view = agent.conversation(cid)
    check("after a take over no return is waiting and the agent stays silent",
          pending_kind(view) != "rto" and said_count(view) == before, (pending_kind(view), kinds(view)[-3:]))
    agent.hand_back(cid)
    agent.receive(cid, "Yes, correct")
    check("and a yes after the hand back writes nothing", world.shipment(2)["status"] != "RTO_CONFIRMED", world.shipment(2)["status"])


def flow_open_state(world):
    agent, cid = world.agent, world.start(3)
    agent.receive(cid, CANCEL)
    agent.receive(cid, "give me a discount")
    agent.receive(cid, "do not cancel")
    view = agent.conversation(cid)
    check("after a price question 'do not cancel' still drops the return", pending_kind(view) != "rto" and last_said(view) == "ask_again", (pending_kind(view), last_said(view)))
    agent.receive(cid, "Yes, correct")
    check("and a yes after it writes nothing (open state)", world.shipment(3)["status"] != "RTO_CONFIRMED", world.shipment(3)["status"])


def check_agent():
    world = World()
    try:
        for flow in (flow_plain_return, flow_failed_write, flow_desk_took_over, flow_open_state):
            world.fake.fail_next(0)
            guarded(flow.__name__, flow, world)
        clock = world.app(internal_clock=True, clock_seconds=3600).extensions.get("ndr_clock")
        alive = [thread for thread in threading.enumerate() if thread.name == "ndr-clock" and thread.is_alive()]
        check("create_app with the clock on leaves a living thread named ndr-clock", clock is not None and len(alive) >= 1, len(alive))
        if clock is not None:
            clock.stop()
    finally:
        world.stop()
    check("tests/test_web.py looks for the living clock thread", "ndr-clock" in p8.read("tests/test_web.py") and "is_alive" in p8.read("tests/test_web.py"))


def check_shape():
    source = p8.read("app/understand.py")
    for name in ("CANCEL_THEN_NO", "NOT_ABOUT_PARCEL", "WANT_OR_TAKE"):
        check("understand.py no longer has %s" % name, name not in source)
    body = re.search(r"\ndef keeps_order\(.*?(?=\n\n\ndef |\Z)", source, re.S)
    lines = [line for line in (body.group(0).strip().splitlines() if body else [])]
    check("keeps_order is one function of at most 15 lines", body is not None and len(lines) <= 15, len(lines))
    check("keeps_order uses no look-ahead and no look-behind", body is not None and "(?" not in body.group(0))


def check_limits():
    for path, limit in LIMITS.items():
        count = len(p8.read(path).splitlines())
        check("%s has at most %d lines" % (path, limit), count <= limit, count)


def check_earlier_pieces_and_tests():
    p8.earlier_piece("ai/p8/check.py")  # it runs p7, which runs p5, p4 (with p2 and p3) and p6
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least 315 tests in total", found is not None and int(found.group(1)) >= 315, found.group(1) if found else None)


def main():
    guarded("limits", check_limits)
    guarded("shape", check_shape)
    guarded("understand", check_understand)
    guarded("agent", check_agent)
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
