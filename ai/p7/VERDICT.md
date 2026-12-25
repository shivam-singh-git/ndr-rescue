VERDICT: PASS

No finding is a must fix. Three are should fix. Two of those can lead to a write that the customer did not clearly ask for, but in both the code follows the letter of the SPEC.

What was run:

- `python3 ai/p7/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes. The check also confirms the count of at least 285.
- `ai/p2/check.py`: 300 of 300. It fails only on two old line limits (`db.py`, `agent.py`).
- `ai/p4/check.py`: PASS. `ai/p6/check.py`: fails only on two old line limits. `ai/p5/check.py` was run by the P7 check, which found nothing but line limits.
- `eval/run_eval.py --pack pack`: overall 100.0%.
- My own probes against `tests/fake_tms.py`, and 11 broken rules plus a control run, in copies outside the repo.

"Reproduced" means that a probe showed it. The real TMS, a real LLM, PostgreSQL and a browser were not tried. There are no earlier verdicts for P7.

## Findings

1. **should fix** - `app/agent.py:405-406`, `app/understand.py:346-348`: "do not cancel" as the answer to the cancel question keeps the return alive (reproduced).
   - `cancel it`, then `do not cancel` (or `cancel mat karo`): the customer is asked "We will cancel this delivery ... Shall we?" again. `Yes, correct` then writes the RTO.
   - This happens whenever there is no LLM answer: no key, a failed call, or an `ADDRESS_ISSUE` conversation, where the LLM is never asked. With an LLM answer of `unclear` or `yes`, `_weighed_opinion` (`app/agent.py:87-89`) turns the message into a no. Its comment gives the reason: "Do not cancel" must not leave a return waiting.
   - Why not a must fix: B1 (the rules give `unclear`) and B4.3 (unclear gets the question again) together ask for exactly this, and the yes answers an open and clear question. The gap is in the SPEC.
   - Suggested: when the pending action is `rto` and the message matches `KEEP_ORDER_PHRASES`, treat it as a `no`.

2. **should fix** - `app/agent.py:729-737`, `app/web.py:231-239`: a message of the desk does not close the question (reproduced).
   - `POST /api/console/conversations/<id>/messages` works without a take over. After `cancel it`, the desk text `Shall we call you?` and the customer's `yes`, the RTO is written.
   - B4.1 speaks only of texts that the agent sends, so the SPEC is met. It is still a path where `confirm_open` stays true although another text was sent (VERIFY point 1).
   - The console page is safe: it refuses a desk message outside `human`, and a take over with a hand back leaves the state `open`.
   - Suggested: call `_set_confirm_open(row, False)` in `send_as_human`.

3. **should fix** - `app/understand.py:130`: `KEEP_ORDER_PHRASES` has no Tamil phrase, so B1 does nothing in Tamil (reproduced).
   - `ரத்து செய்ய வேண்டாம்` and `ரத்து செய்யாதீர்கள்` ("do not cancel") are read as `rto` without a conflict, so the LLM is not asked and the customer gets the cancel question.
   - The same holds for `रद्द न करें`, `cancel nahi karna`, `cancel na karo` and `please never cancel`.
   - The SPEC asks only for the phrases that the code knows, and a yes is still needed.

4. **note** - `app/agent.py:425`, `app/agent.py:150-152`: the comment says that a failure in between never leaves a question open. There is a small gap (reproduced by a simulated crash).
   - `_draft` hands on the old `confirm_open: true`, and `_ask_to_confirm` stores the new day with it before `_say` closes it. If the process dies between those two statements, a yes to the old question books the new day, which the customer named but was not shown.
   - Dropping `confirm_open` from `pending` before the update closes the gap.

5. **note** - `app/understand.py:249-252`: `may_confirm` no longer refuses a message that starts with "is", as B3 asks. So for `is it done` a single wrong `yes` of the LLM writes (reproduced with a fake LLM). The rules alone read it as `unclear`.

6. **note** - `app/db.py:47-48`: the connection keeps psycopg's automatic prepared statements. From general knowledge, not tried: these can fail behind a pooler in transaction mode, which Supabase offers on port 6543. Use the session pooler or a direct connection, or pass `prepare_threshold=None`. Try it before going live.

7. **note** - `app/db.py:261-268`: when an insert into `messages` or `events` was applied and then runs again, the primary key refuses the second run. That error is not a connection error, so it is raised and `fail_safe` hands the customer to the desk, although the row was stored. The docstring does say that the statement can be refused and raise. From reading the code.

8. **note** - `tests/test_db.py`: no unit test covers an error that is not about the connection. With `except Exception` in `Database._run`, all unit tests still pass (tried). `ai/p7/check.py` does cover it.

9. **note** - `app/main.py:72-74`: a `PILOT_BRANDS` that holds only commas or spaces means "every brand", without a warning. A misspelt brand is not reported either, but it shows up as `other_brand` in the poll result.

10. **note** - `app/agent.py:645-647`: after a crash between a confirmed yes and its result, an unclear message such as `hello` now gets the question again, so `tick` no longer finishes the write and waits for a new yes. This follows from B4.3, and the changed test says so. If the customer never answers, the row goes to the desk, where the retry button still works.

11. **note** - `app/understand.py:255-274`: `ok ❓` and `ok 🚫` are a `yes`, because B3 drops these emoji (reproduced). By VERIFY point 2 this is for the next piece.

12. **note** - `app/replies.py:259-267`: `reattempt_question` is not called anywhere in `app/` or `tests/`. It is older than this piece and can be removed.

13. **note** - the working tree also has one new line in `ai/p5/run.log`. It is a log line about the commit of P5. Git cannot tell who made it.

## The requirements of the SPEC

- **A**: met. Both functions have the given names, and the timeout and the keepalives have the given values. SQLite runs as before.
- **B1**: met for the known phrases. See findings 1 and 3.
- **B2**: met. `ok 👎`, `yes ❌`, `yes 👎🏽` and `👎👎` are `no`. `all good 👎` and `that is right ❌` are `unclear`.
- **B3**: met. The nine fillers are gone, both lists match the SPEC word for word, and the special cases for "is" and for a laugh at the start are removed.
- **B4**: met. All confirmation questions go through `_ask_to_confirm`, and the three examples hold.
- **C**: met. **D**: met, all three.
- **Rules**: line limits, function length, docstrings and imports are fine, and there is no new module.
- **Tests**: 22 new test methods. Every numbered item that changes behaviour has one, except the part of A2 named in finding 8.

## The points of VERIFY.md

1. Open question: holds, except for finding 2 and the crash gap of finding 4.
   - After each of the four kinds of question I sent the hint, the no-promise text and small talk, and then `Yes, correct`. After the hint the question came again. After the no-promise text the customer got the redirect. Neither wrote anything. After small talk the question was repeated, and the yes answered it.
   - A take over with a hand back wrote nothing after a yes.
   - The flag is in the database, so it survives a restart: an open question can be confirmed, a closed one is asked again.
   - When the proposed day has passed, a new day is proposed and needs its own yes.
2. The yes and no rules do what B3 says. Odd wordings are in finding 11.
3. "Do not cancel": the rules never read a known phrase as a return. The two gaps are findings 1 and 3. An LLM that answers `rto` to it still leads to the cancel question, which needs a yes.
4. Database retry: the lock is held across the reopen, a second failure is raised, and another error is not retried. No log line or exception text that the code builds holds the URL. A failed reopen leaves a closed connection, so the next statement tries again. The docstring is honest (finding 7).
5. Samples: 300 of 300, and the eval reports 100.0%. For the accuracy before this piece I rely on the 100.0% in `ai/p6/VERDICT.md`. I could not rerun the eval on the old commit, because the command to unpack it was denied.
6. Pilot brands: other brands do not count towards `max_new`, and the page logic is unchanged, so the cursor moves as before and a pilot NDR deeper in the list is reached by a later poll.
7. Page fixes: the AWB goes through the same automatic escaping as every other value. Nothing is marked safe.
8. Files: only allowed files changed, apart from finding 13. The replaced rules are gone. The older checks fail on line limits only.
9. Unit tests: real. 10 of 11 broken rules made at least one test fail. The one that survived is finding 8.

## The findings that this piece had to resolve

- `ai/p6/VERDICT.md` 1: resolved for a fresh conversation and the known phrases. The rest is in findings 1 and 3.
- `ai/p6/VERDICT.md` 2, 3 and 4: resolved.
- `ai/p5/VERDICT.md` 1, 2 and 13: resolved.
