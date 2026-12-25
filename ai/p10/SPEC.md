# SPEC P10: the clock asks the database once, and two leftovers of P9

## Why this piece exists

Every minute `Agent.tick` reads each open conversation one by one, with three statements per conversation. On the live site 150 open chats meant about 450 statements a minute, most of them for chats that were not due. One statement can find the few conversations that are due.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Files

Changed, only as described below: `app/db.py`, `app/agent.py`, `app/understand.py`, and the test files `tests/test_db.py`, `tests/test_agent.py` and `tests/test_understand.py`.

Do not touch anything else, and nothing inside `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15, the standard library and `flask` only. No `async`. Every function at most 40 lines, every class and function with a docstring.
- Line limits: `db.py` 310, `agent.py` 810, `understand.py` 500. The checks of earlier pieces may report their older, lower limits; that is the only failure they may report.
- `python3 ai/p2/check.py` replays the 300 samples. It must stay at 300 of 300.
- You are done only when `python3 ai/p10/check.py` prints `CHECK: PASS`. If `ai/p10/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## A. The tick

1. `db.silent_conversations(database, before)` returns a list with the ids of the conversations that are in the state `open` or `awaiting_confirmation` and whose latest message was sent by the agent at or before the moment `before`. `before` is a timestamp in the text form that the agent stores. It is one SQL statement, and it works on SQLite and on PostgreSQL.
2. `Agent.tick` calls it with the moment "now minus the shorter of `reminder_after_seconds` and `handoff_after_seconds`" and handles only these conversations, with `_tick_one` as it is today. `_tick_one` still decides exactly. The statement is a first sieve only, and it must never leave out a conversation that is due.
3. Nothing else changes: the same reminders at the same moments, the same hand-overs, the same counts in the answer of `tick`, and the same repair of opt-outs and of interrupted writes at the start of a tick.
4. A tick with nothing due runs at most 6 statements, however many conversations are open. A tick with `n` due conversations runs at most `6 + 12 * n` statements.

## B. "I don't want it cancelled" (`app/understand.py`, finding 1 of `ai/p9/VERDICT.md`)

The refusal phrases `don't want it`, `dont want it`, `do not want it`, `don't want this`, `dont want this` and `do not want this` hide the "no" of `I don't want it cancelled`. P9 repaired a few exact wordings with a second list. Make it simple instead:

1. Take these six phrases out of `REFUSAL_PHRASES`.
2. `KEEP_PHRASES` holds the five Tamil phrases only. Remove the English phrases that are built into it.
3. What follows: `I don't want it cancelled`, `I do not want this cancelled`, `I don't want this order cancelled` and `I dont want it to be canceled` keep the order (never `rto`, `conflict` true) by the main rule. `I don't want it, cancel it` is no longer a plain return: it is "unsure" (not `rto`, `conflict` true). This is accepted on purpose, as in Amendment 3 of P9.
4. Everything else that `ai/p9/check.py` asks for stays as it is.

## C. Undo the squeezing (`app/understand.py`, finding 2 of `ai/p9/VERDICT.md`)

To fit a line limit, P9 wrote the helper `_clause_parts` into `_parse_address` and packed some lists closer together. The limit is higher now. Put the helper back as it was, and write the squeezed lists and lines in the normal style of the file. No behaviour changes. This was the helper:

```python
def _clause_parts(clause, pincode):
    """Split the clause at commas and take the pincode and its label out."""
    parts = []
    for part in clause.split(","):
        if pincode and pincode in part:
            part = re.sub(PINCODE_LABEL + pincode, "", part, flags=re.IGNORECASE)
        part = part.strip(" .:-।!?")
        if part:
            parts.append(part)
    return parts
```

## Tests

For section B, one test per group of point 3; change or remove the older tests that state the opposite. For section A, at least 7 new test methods: a conversation that is not yet due, one due for its reminder, one due for the hand-over, one where the customer wrote last, one in `awaiting_confirmation`, one in a state that is not looked at (`needs_human`), and the count of statements for a tick with many open conversations.
