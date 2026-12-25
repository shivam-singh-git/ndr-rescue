#!/usr/bin/env python3
"""Pass/fail checks for piece P10 (the clock asks the database once).

No real LLM and no real TMS. The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import datetime
import importlib
import importlib.util
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
_SPEC = importlib.util.spec_from_file_location("p8check", os.path.join(ROOT, "ai", "p8", "check.py"))
p8 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(p8)
check, guarded, World, FAILURES = p8.check, p8.guarded, p8.World, p8.FAILURES

LIMITS = {"app/db.py": 310, "app/agent.py": 810, "app/understand.py": 500}
OPEN = 30
MINIMUM_TESTS = 330
KEEP = ("I don't want it cancelled", "I do not want this cancelled", "I don't want this order cancelled", "I dont want it to be canceled",
        "do not cancel", "cancel mat karo", "Cancel? Nahi karna", "ரத்து செய்ய வேண்டாம்", "I don't want it, cancel it")
RETURNS = ("Cancel. Nahi chahiye", "I never ordered this. Cancel it.", "Maine order hi nahi kiya. Cancel karo", "cancel nahi lena")


class Counter:
    """Counts the statements that reach the database."""

    def __init__(self, database):
        self.count = 0
        self._run = database._run
        database._run = self.run

    def run(self, *arguments, **named):
        self.count += 1
        return self._run(*arguments, **named)

    def during(self, function):
        """Run a function and return (its answer, the number of statements it made)."""
        before = self.count
        answer = function()
        return answer, self.count - before


def at(world, minutes):
    world.time.moment = p8.START + datetime.timedelta(minutes=minutes)


def check_tick():
    world = World(count=OPEN)
    try:
        agent = world.agent
        ids = [world.start(index) for index in range(OPEN)]
        counter = Counter(world.database)
        at(world, 10)
        answer, statements = counter.during(agent.tick)
        check("nothing due after 10 minutes", answer == {"reminders": 0, "handed_to_ops": 0}, answer)
        check("a tick with nothing due runs at most 6 statements for %d open chats" % OPEN, statements <= 6, statements)
        at(world, 20)
        for conversation_id in ids[:3]:
            agent.receive(conversation_id, "hello??")
        at(world, 31)
        answer, statements = counter.during(agent.tick)
        check("after 31 minutes the 27 silent chats get their reminder", answer == {"reminders": 27, "handed_to_ops": 0}, answer)
        check("that tick runs at most 6 + 12 * 27 statements", statements <= 6 + 12 * 27, statements)
        answer, statements = counter.during(agent.tick)
        check("a second tick at the same moment does nothing, cheaply", answer == {"reminders": 0, "handed_to_ops": 0} and statements <= 6, (answer, statements))
        at(world, 51)
        answer = agent.tick()
        check("after 51 minutes the 3 chats that wrote at minute 20 get theirs", answer == {"reminders": 3, "handed_to_ops": 0}, answer)
        at(world, 92)
        answer = agent.tick()
        check("after 92 minutes the 27 go to the desk", answer == {"reminders": 0, "handed_to_ops": 27}, answer)
        at(world, 112)
        answer, statements = counter.during(agent.tick)
        check("after 112 minutes the last 3 go to the desk", answer == {"reminders": 0, "handed_to_ops": 3}, answer)
        at(world, 300)
        answer, statements = counter.during(agent.tick)
        check("later ticks have nothing left and stay cheap", answer == {"reminders": 0, "handed_to_ops": 0} and statements <= 6, (answer, statements))
        states = [agent.conversation(conversation_id)["state"] for conversation_id in ids]
        check("all %d chats ended with the desk" % OPEN, states.count("needs_human") == OPEN, states[:5])
    finally:
        world.stop()


def check_sieve():
    database_module = importlib.import_module("app.db")
    world = World(count=6)
    try:
        agent = world.agent
        ids = [world.start(index) for index in range(6)]
        at(world, 40)
        agent.receive(ids[1], "Please come tomorrow evening")   # awaiting_confirmation, the agent wrote at minute 40
        agent.take_over(ids[2])                                   # human: never listed
        limit = (p8.START + datetime.timedelta(minutes=30)).isoformat()
        found = database_module.silent_conversations(world.database, limit)
        check("silent_conversations returns a list of ids", isinstance(found, list) and all(isinstance(item, str) for item in found), found[:2])
        check("it lists the chats that are silent since the start", set(found) == {ids[0], ids[3], ids[4], ids[5]}, len(found))
        later = (p8.START + datetime.timedelta(minutes=41)).isoformat()
        found = set(database_module.silent_conversations(world.database, later))
        check("a chat that waits for a yes is listed once it is silent long enough", ids[1] in found and ids[2] not in found, sorted(found) == sorted(set(ids) - {ids[2]}))
        early = (p8.START - datetime.timedelta(minutes=1)).isoformat()
        check("nothing is listed before the first message", database_module.silent_conversations(world.database, early) == [])
    finally:
        world.stop()


def check_understand():
    module = importlib.import_module("app.understand")
    for text in KEEP:
        got = module.understand(text)
        check("understand: %r is not a plain return" % text, got["intent"] != "rto" and got["conflict"] is True, (got["intent"], got["conflict"]))
    for text in RETURNS:
        got = module.understand(text)
        check("understand: %r is still a return" % text, got["intent"] == "rto" and got["conflict"] is False, (got["intent"], got["conflict"]))
    check("no refusal phrase speaks of wanting", not any("want" in phrase for phrase in module.REFUSAL_PHRASES))
    check("KEEP_PHRASES holds the five Tamil phrases only", len(module.KEEP_PHRASES) == 5 and all("ரத்து" in phrase for phrase in module.KEEP_PHRASES), len(module.KEEP_PHRASES))
    check("the helper _clause_parts is back", callable(getattr(module, "_clause_parts", None)))
    got = module.understand("The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038")
    check("an address is still read as before", (got.get("line1"), got.get("landmark"), got.get("pincode")) == ("Flat 302, Shanti Apartments, Sector 21", "SBI ATM", "560038"),
          (got.get("line1"), got.get("landmark"), got.get("pincode")))


def check_limits():
    for path, limit in LIMITS.items():
        count = len(p8.read(path).splitlines())
        check("%s has at most %d lines" % (path, limit), count <= limit, count)
    source = p8.read("app/agent.py")
    body = re.search(r"\n    def tick\(self\):.*?(?=\n    def )", source, re.S)
    check("tick uses the sieve", body is not None and "silent_conversations" in body.group(0))


def check_earlier_pieces_and_tests():
    p8.earlier_piece("ai/p9/check.py")  # it runs p8, p7, p5, p4 (with p2 and p3) and p6
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    output = run.stdout + run.stderr
    found = re.search(r"Ran (\d+) tests?", output)
    check("unit tests: the run passes", run.returncode == 0, output[-700:])
    check("unit tests: at least %d tests in total" % MINIMUM_TESTS, found is not None and int(found.group(1)) >= MINIMUM_TESTS, found.group(1) if found else None)


def main():
    guarded("limits", check_limits)
    if not hasattr(importlib.import_module("app.db"), "silent_conversations"):
        check("app.db has silent_conversations", False)
        print("CHECK: FAIL")
        return 1
    guarded("understand", check_understand)
    guarded("sieve", check_sieve)
    guarded("tick", check_tick)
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
