VERDICT: PASS

No finding is a must fix. Reminders, hand-overs and counts are the same as before, and sections B and C do what the SPEC asks. The most important thing left is finding 1: the statement limit of A4 is not kept between the shorter and the longer wait. The code follows A1 and A2 exactly there, and those two points contradict A4, so the SPEC has to change first.

What was run:

- `python3 ai/p10/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 333 tests.
- `python3 ai/p2/check.py`: 300 of 300. It fails only on its old line limits for `understand.py`, `db.py` and `agent.py`.
- `python3 ai/p8/check.py` and `python3 ai/p9/check.py`: each fails only on its old line limit for `understand.py`.
- My own probes against `tests/fake_tms.py`, with the committed files as the old version. They are named below where they matter.

"Measured" and "reproduced" mean that a probe showed it. "From reading" means that it was not run. PostgreSQL, a real LLM and the real TMS were not tried.

## Findings

1. **should fix** - `app/agent.py:684-687`, `app/db.py:111-118`: A4 says that a tick with nothing due runs at most 6 statements, however many conversations are open. That does not hold while chats wait for the hand-over (measured).
   - With the default waits, a chat that got its reminder at minute 30 is listed again from minute 60 to minute 90, although it is not due. Each such chat costs 3 statements per tick.
   - 30 such chats: 93 statements in a tick with nothing due. 150 such chats: 453, which is the number that the SPEC wants to get rid of. At minutes 10, 29, 31 and 45 a tick took 3 statements.
   - The chats of a phone that opted out in another conversation stay `open`, so they are listed for good. 20 chats of one such phone took 41 statements per tick, still after 5 days.
   - Why it is not a must fix: A1 fixes what the statement returns, and A2 fixes the moment and says that `_tick_one` stays as it is. No code can follow both and also keep A4. No reminder or hand-over is wrong because of it.
   - Suggested, not tried: amend A1 and A2 so that the statement takes two moments. It would use the reminder moment where `reminder_at` is null, and the hand-over moment where it is not. It could also leave out phones that are in `opt_outs`. It stays one statement.

2. **note** - `tests/test_agent.py:389-446`: no test uses a hand-over time that is shorter than the reminder time. When I changed `tick` to use `reminder_after_seconds` alone, no test failed (reproduced). The code itself is right in that case. The SPEC does not ask for this test, but it would guard the `min(...)` of `app/agent.py:684`.

3. **note** - `tests/test_agent.py:434`: the statement count is tested at minute 1 and at the reminder only, and `ai/p10/check.py` does not count between minutes 60 and 90 either. That is why finding 1 passes every check.

4. **note** - `app/understand.py:140-145`: plain returns that are now unsure, as section B accepts (reproduced): `I don't want it, cancel it`, `cancel this order, I don't want it`, `Cancel it. I do not want this.`
   - One effect that the SPEC does not mention: when the agent has just asked for a yes to a return, `I don't want it, cancel it` drops that return. The answer is "No problem. Please tell us what you would like instead." (`_withdraw_return`, `app/agent.py:285`). A customer who insists on the return hears the opposite. Nothing wrong is written.

5. **note** - `app/understand.py:133`: `do not want ரத்து`, with the Tamil cancel word, is a return without a conflict, as before this piece (reproduced). `CANCEL_WORDS` has no Tamil word, because Tamil is limited to the five phrases. A customer would hardly mix the two like this.

6. **note** - `app/understand.py:141`: `I did not order you to cancel` is still a return without a conflict (reproduced). Finding 1 of `ai/p9/VERDICT.md` left `did not order` for its own decision, and this SPEC does not touch it.

7. **note** - `app/agent.py:122-125`: when both waits are set to a huge number, for example 99999999999 seconds to switch them off, `tick` now raises `OverflowError` (reproduced). From reading, the old code only compared numbers and did not fail. It needs more than about 2,000 years in both settings.

8. **note** - `app/agent.py:657`: `_finish_interrupted_writes` now uses the new helper `_moment_before`. The SPEC does not describe this change. The behaviour is the same, and it avoids writing the same two lines twice.

9. **note** - `tests/test_db.py`: the SPEC lists this file as changed, but it is not. The tests of `silent_conversations` are in `tests/test_agent.py`, where the clock is. All seven cases that the SPEC names are there.

10. **note** - `ai/p9/run.log:121`: one line was added, about the commit of P9. It fits the script that runs the pieces, not the worker, but I cannot prove who wrote it.

## The requirements of the SPEC

- **A1**: met. One statement, a list of ids, the right states, sender and moment.
- **A2**: met as written.
- **A3**: met, see point 3 below.
- **A4**: the second sentence is met: 333 statements for 30 due reminders (limit 366) and 183 for 30 due hand-overs. The first sentence is not met between the two waits, see finding 1.
- **B1 to B4**: met. The six phrases are gone and no other refusal phrase changed. `KEEP_PHRASES` holds the five Tamil phrases. The four messages of B3 keep the order, and `I don't want it, cancel it` is unsure.
- **C**: met. `_clause_parts` is back word for word. `PROMISE_PHRASES` and `SLOT_PHRASES` have a wider layout again. No constant except `REFUSAL_PHRASES` and `KEEP_PHRASES` has a new value.
- **Rules**: `db.py` has 304 lines, `agent.py` 769 and `understand.py` 486, all within the limits. The checks for function length, docstrings, imports and `async` pass.
- **Tests**: 7 new methods for section A and one per group of B3. The older test of `I don't want it cancelled` now holds the four messages of B3.

## The points of VERIFY.md

1. The sieve: passed.
   - Comparing the timestamps as text is safe. The agent always stores UTC with six digits of a second and `+00:00`, so every value has 32 characters. The first committed version of `app/agent.py` already did so, so older rows are fine too.
   - A moment without a fraction, such as `...05:00:00+00:00`, would sort before `...05:00:00.000000+00:00`. `tick` never makes one, because `_moment_before` always writes six digits.
   - The exact limit, one microsecond before and one after gave the right answer in 24 cases, with four different fractions and with either wait as the shorter one.
2. PostgreSQL: right, from reading. After the translation the statement has one `%s` and no other percent sign. It uses only a join, `IN` and a subquery with `MAX`. The bare names in the subquery belong to its own `messages`. The primary key of `messages` rules out double ids. All values have the same shape, so a language-specific sort order does not change the comparison.
3. Same behaviour: passed. I ran the committed `app/agent.py` and the new one through 130 random histories of 40 steps with 8 chats each. They had messages, take overs, hand backs, desk messages, STOPs and four pairs of waits. States, outcomes, messages, events, their times and the counts were the same in all 130. In 30 of them my probe used a wrong API key, so their TMS writes failed. The other 100 used the right key, but only a few bookings happened in them.
4. Sections B and C: passed. 2,184 messages that combine "don't want", "dont want" or "do not want" with a cancel word gave no return without a conflict. The only exception I found is finding 5. `_parse_address` gave the same parts as the committed file for 14 addresses of my choice and 5,000 random ones.
5. Samples: 300 of 300.
6. Files: in `app/` and `tests/` only allowed files changed. The older checks fail on line limits only. See finding 10 for `ai/`.
7. Unit tests: real. I broke seven rules in memory, not in a copy on disk. Six of them made at least one matching test fail: the sender ignored, "before" instead of "at or before", `awaiting_confirmation` left out, all states listed, the longer wait used, and a refusal phrase put back. The seventh is finding 2. Three log tests also failed in every run, with and without a broken rule, because my probe switches logging off. They pass in the normal run.

## The earlier verdicts

There is no `ai/p10/VERDICT-round1.md` or `ai/p10/VERDICT-round2.md`. The two should fix findings of `ai/p9/VERDICT.md`, which this piece is about:

- Finding 1, `I don't want this order cancelled` and its relatives: resolved, apart from `did not order` (finding 6). With a return waiting, `I don't want this order cancelled` and then `ok` wrote nothing.
- Finding 2, `_clause_parts` and the squeezed `PROMISE_PHRASES`: resolved.
