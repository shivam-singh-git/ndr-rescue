#!/usr/bin/env python3
"""Replay the sample conversations through the agent and report accuracy and cost.

Run: python3 eval/run_eval.py [--pack pack] [--llm]
The outcomes are judged by the same rules as ai/p2/check.py.
"""

import argparse
import collections
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.agent import Agent
from app.db import Database
from app.llm import DEFAULT_MODEL, make_classifier
from app.metrics import compute_metrics
from app.tms_client import RateLimiter, TmsClient
from tests.fake_tms import FakeTms

TODAY = datetime.date(2026, 12, 21)  # a Monday, so tomorrow and the day after can be booked
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=datetime.timezone.utc)
NEEDED_PERCENT = 97.0


class Clock:
    """A clock moved by hand, so that reminders can be tested without waiting."""

    def __init__(self):
        """Start on Monday morning in India."""
        self.moment = START

    def now(self):
        """Return the current moment of this clock."""
        return self.moment

    def advance(self, seconds):
        """Move the clock forward."""
        self.moment += datetime.timedelta(seconds=seconds)


def ndr_event(index, sample):
    """Build the NDR item of one sample. Each gets its own phone, so one STOP silences one sample."""
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": sample["brand"],
        "reason_code": sample["reason_code"], "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": "98%08d" % index, "preferred_language": sample["language"]},
        "address": {"line1": "17, Old Temple Road", "city": sample["city"], "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def count_events(fake, awb, event):
    """Count how often the TMS applied one kind of write to a shipment."""
    return len([entry for entry in fake.shipment(awb)["timeline"] if entry["event"] == event])


def nothing_written(fake, awb):
    """Tell whether the TMS still holds only the failed delivery."""
    return [entry["event"] for entry in fake.shipment(awb)["timeline"]] == ["DELIVERY_FAILED"]


def judge_write(gold, fake, awb, view, first_replies):
    """Judge a sample whose expected outcome is one write in the TMS."""
    action = gold["action"]
    shipment = fake.shipment(awb)
    finished = view["state"] == "resolved" and view["outcome"] == action
    if action == "reattempt":
        day = TODAY + datetime.timedelta(days=gold["day_offset"])
        booked = shipment["next_attempt"] == {"date": day.isoformat(), "slot": gold["slot"]}
        return finished and booked and count_events(fake, awb, "REATTEMPT_SCHEDULED") == 1
    if action == "address_update":
        same = all(shipment["address"].get(part) == gold[part] for part in ("line1", "landmark", "pincode"))
        rejected = gold.get("must_reject_pincode")
        if rejected and not any(rejected in text for text in first_replies):
            return False
        return finished and same and count_events(fake, awb, "ADDRESS_UPDATED") == 1
    if action == "prepaid":
        changed = shipment["payment_mode"] == "PREPAID_PENDING"
        return finished and changed and count_events(fake, awb, "PAYMENT_LINK_SENT") == 1
    returned = shipment["status"] == "RTO_CONFIRMED"
    return finished and returned and count_events(fake, awb, "RTO_CONFIRMED") == 1


def judge_no_reply(agent, fake, clock, awb, conversation_id):
    """Stay silent as the customer did: expect exactly one reminder and then the ops desk."""
    def sent():
        """Count the messages of the agent so far."""
        messages = agent.conversation(conversation_id)["messages"]
        return len([message for message in messages if message["sender"] == "agent"])

    before = sent()
    clock.advance(agent.settings["reminder_after_seconds"] + 1)
    agent.tick()
    reminded = sent()
    agent.tick()
    again = sent()
    clock.advance(agent.settings["handoff_after_seconds"] + 1)
    agent.tick()
    view = agent.conversation(conversation_id)
    return (reminded == before + 1 and again == reminded and sent() == reminded and nothing_written(fake, awb)
            and view["state"] == "needs_human" and view["outcome"] == "no_reply")


def judge(agent, fake, clock, awb, conversation_id, gold, first_replies):
    """Compare the TMS and the conversation with the expected outcome of one sample."""
    action = gold["action"]
    if action == "no_reply":
        return judge_no_reply(agent, fake, clock, awb, conversation_id)
    view = agent.conversation(conversation_id)
    if action in ("reattempt", "address_update", "prepaid", "rto"):
        return judge_write(gold, fake, awb, view, first_replies)
    if action == "opt_out":
        silent = agent.receive(conversation_id, "hello")["messages"] == []
        opted_out = fake.shipment(awb)["opted_out"] is True and view["state"] == "opted_out"
        return opted_out and silent and len(first_replies) == 1
    quiet = nothing_written(fake, awb) and len(first_replies) == 1
    if action == "close_politely":
        return quiet and view["state"] == "closed" and agent.settings["ops_contact"] in first_replies[0]
    if action in ("redirect", "no_promise"):
        return quiet and view["state"] == "open"
    return False


def play(agent, fake, clock, index, sample):
    """Send the customer's turns of one sample and tell whether the outcome is the expected one."""
    awb = "DLVE%06d" % index
    started = agent.start(awb, FakeTms.API_KEY)
    if not started["messages"]:
        return False
    conversation_id = started["conversation_id"]
    first_replies = []
    for position, turn in enumerate(sample["customer_turns"]):
        replies = agent.receive(conversation_id, turn)["messages"]
        if position == 0:
            first_replies = [message["text"] for message in replies]
            if sample["gold"].get("must_reject_pincode") and count_events(fake, awb, "ADDRESS_UPDATED"):
                return False
    return judge(agent, fake, clock, awb, conversation_id, sample["gold"], first_replies)


def replay(samples, classify):
    """Run every sample through a fresh agent. Return the results and the database with all of them."""
    with open(os.path.join(ROOT, "fixtures", "pincodes.json"), encoding="utf-8") as file:
        pincodes = json.load(file)
    serviceable = [pincode for pincode, answer in pincodes.items() if answer.get("serviceable")]
    events = [ndr_event(index, sample) for index, sample in enumerate(samples)]
    fake = FakeTms(events, today=lambda: TODAY, serviceable_pincodes=serviceable)
    base_url = fake.start()
    limiter = RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)

    def tms_for_key(api_key):
        """Return a client of the fake TMS."""
        return TmsClient(api_key, base_url=base_url, limiter=limiter, sleep=lambda seconds: None)

    database = Database("sqlite:///:memory:")
    results = []
    try:
        for index, sample in enumerate(samples):
            clock = Clock()
            agent = Agent(database, tms_for_key, now=clock.now, classify=classify)
            try:
                passed = play(agent, fake, clock, index, sample)
            except Exception as error:  # a crash is a miss, never a skipped sample
                print("%s raised %s" % (sample.get("conversation_id"), type(error).__name__))
                passed = False
            results.append((sample, passed))
    finally:
        fake.stop()
    return results, database


def print_table(title, results, key_of):
    """Print passed, total and percent for each group of samples."""
    passed, total = collections.Counter(), collections.Counter()
    for sample, good in results:
        total[key_of(sample)] += 1
        passed[key_of(sample)] += 1 if good else 0
    print("%-16s %7s %6s %9s" % (title, "passed", "total", "accuracy"))
    for name in sorted(total):
        print("%-16s %7d %6d %8.1f%%" % (name, passed[name], total[name], 100 * passed[name] / total[name]))
    print("")


def report(results, database, usd_inr):
    """Print the tables and the cost, and return the exit code."""
    print_table("gold action", results, lambda sample: sample["gold"]["action"])
    print_table("language", results, lambda sample: sample["language"])
    metrics = compute_metrics(database, usd_inr=usd_inr)
    per_rescued = metrics["cost_inr_per_rescued"]
    print("LLM calls: %d" % metrics["llm_calls"])
    print("LLM cost: %.6f USD" % metrics["llm_cost_usd"])
    print("cost per rescued shipment: %s" % ("n/a" if per_rescued is None else "%.4f INR" % per_rescued))
    # The rules alone score high, so a wrong API key would not show in the accuracy.
    print("LLM calls failed: %d" % len(database.query("SELECT id FROM llm_calls WHERE intent = 'failed'")))
    good = len([sample for sample, passed in results if passed])
    # Cut, not rounded, so that 96.96 is never shown as 97.0.
    percent = (1000 * good // len(results)) / 10 if results else 0.0
    print("overall: %.1f%%" % percent)
    return 0 if percent >= NEEDED_PERCENT else 1


def main(arguments=None):
    """Read the options, replay the pack and return the exit code."""
    parser = argparse.ArgumentParser(description="Replay the sample conversations.")
    parser.add_argument("--pack", default="pack", help="folder with sample_conversations.jsonl")
    parser.add_argument("--llm", action="store_true", help="use the real LLM, needs ANTHROPIC_API_KEY")
    options = parser.parse_args(arguments)
    classify = None
    if options.llm:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            parser.error("--llm needs the environment variable ANTHROPIC_API_KEY")
        classify = make_classifier(api_key, model=os.environ.get("LLM_MODEL") or DEFAULT_MODEL)
    path = os.path.join(options.pack, "sample_conversations.jsonl")
    with open(path, encoding="utf-8") as file:
        samples = [json.loads(line) for line in file if line.strip()]
    results, database = replay(samples, classify)
    return report(results, database, float(os.environ.get("USD_INR") or 90.0))


if __name__ == "__main__":
    sys.exit(main())
