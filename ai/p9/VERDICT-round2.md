VERDICT: FAIL

One finding is a must fix: common ways to say "do not cancel" that P8 understood are now read as a plain return, and an "ok" after them writes the return. The code follows the letter of SPEC A2 here, so the SPEC needs an amendment together with the code. Sections B, C and D do what the SPEC asks.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 315 tests.
- `python3 ai/p2/check.py`: 300 of 300. It fails only on two old line limits (`db.py`, `agent.py`).
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`. It ran the P7 check, which reported nothing but line limits.
- My own probes: the committed `understand.py` against the new one on 57 messages, all Unicode characters through `may_confirm`, 12 conversations against `tests/fake_tms.py`, and 11 broken rules in copies outside the repo.

"Reproduced" means that a probe showed it. A real LLM, the real TMS and PostgreSQL were not tried. There are no earlier verdicts for P9.

## Findings

1. **must fix** - `app/understand.py:136`: keep-order messages that P8 understood are now `rto` with `conflict` false (reproduced). VERIFY point 1 calls this a must fix.
   - The short phrases count only before a word that starts with `kar` / `कर`, or at the end of a clause. The polite and the past forms of the same verb start with `ki` / `की` / `कि`, and "to be" starts with `ho` / `हो`.
   - Polite, "please do not cancel": `cancel na kijiye`, `please cancel na kijiye`, `order cancel na kijiyega`, `रद्द न कीजिए`, `कृपया रद्द न कीजिए`, `रद्द ना कीजिए`, `रद्द न किया जाए`.
   - "I did not cancel": `maine cancel nahi kiya`, `मैंने रद्द नहीं किया`.
   - "It should not be cancelled": `cancel nahi hona chahiye`, `order cancel na ho`, `रद्द नहीं होना चाहिए`, `रद्द न हो`.
   - Others: `cancel nahi krna`, `cancel na kro`, `cancel nahi please`, `cancel nahi bhai`, `cancel nahi deliver karo`.
   - With the committed code all of these were `unclear` with a conflict.
   - Effect, without an LLM: `cancel na kijiye` gets the cancel question, and `ok` writes `RTO_CONFIRMED`. The same with `maine cancel nahi kiya` and `haan`, and with `रद्द न कीजिए` and `जी`. As `conflict` is false, the LLM is not asked for a second opinion either.
   - Effect on section B: after a failed return write, `cancel na kijiye` does not withdraw the return, and the retry button writes it (reproduced).
   - The argument of the SPEC, that a return is safe to propose because it needs a yes, does not cover this well. The customer said the opposite, and a short "ok" is a likely answer.
   - Suggested: amend A2, then turn the rule around. A short phrase keeps the order unless the next word says "want" or "take" (`chahiye`, `lena`, `चाहिए`, `लेना`). That is as short as today, and an unknown next word falls on the side that writes nothing. All messages of A1 and A2 keep their result, because A1 is decided by the clauses. Add some of the messages above as tests.

2. **should fix** - `app/agent.py:283`, `app/agent.py:288`: the return is dropped in one database write and the state is changed in a later one.
   - When the process dies or the database fails in between, the row says `awaiting_confirmation` with nothing pending. The next `yes` then raises `AttributeError` at `app/agent.py:392` (reproduced by raising an error at the step between the two). From reading, an unclear message fails too, at `app/agent.py:425`.
   - Nothing wrong is written. P8 changed both columns in one statement, so this is a step back, and the rest of the file takes care to avoid such gaps.
   - Suggested: in the states where the agent speaks, set `state="open"`, `pending=None` and `unclear_count=0` in one `_update`.

3. **note** - `app/agent.py:280-289`: the TMS may already have the return when it is withdrawn.
   - Reproduced: the TMS accepts the return, the process dies before it records that, and the customer writes `do not cancel`. The customer reads "No problem", but the TMS has `RTO_CONFIRMED`, and nothing tells the desk. The same can happen after a timeout, where the timeline says `RETURN_WITHDRAWN`.
   - The SPEC does not ask for more, and P8 behaved the same in the waiting state. A detail on the event, such as "may be at the TMS", would help the desk.

4. **note** - `app/understand.py:208-210`: "a combining mark of a script" is read a little too widely.
   - The variation selectors U+E0100 to U+E01EF, musical marks such as U+1D170 and overlays such as U+0338 also pass `may_confirm` (reproduced). They are not a question or a refusal that a customer would type.

5. **note** - `app/understand.py:202-211`: the closed list also refuses harmless characters: `yes – correct` with a long dash, `ok！` with a full-width mark, and `है` followed by a zero width non-joiner (U+200C), which some Hindi keyboards may insert (reproduced). The SPEC asks for a closed list, and the customer is only asked again.

6. **note** - `app/understand.py:136`: some plain returns or questions are still read as "keep the order": `please cancel na`, where `na` only softens the request, and `cancel nahi kar sakte kya` ("can you not cancel?"). The SPEC asks for the first one. Nothing is written.

7. **note** - `app/understand.py:131`, `app/understand.py:136`: `cancel nahin karna` and `cancel naa karo` are `rto` without a conflict, as before this piece (reproduced). `nahin` is already in `NO_WORDS`, so it is worth adding when finding 1 is fixed.

8. **note** - `app/understand.py:137`: `do not... cancel` was "keep the order" and is now a return, because the dots end a clause (reproduced). A1 asks for exactly this, and the wording is rare.

9. **note** - `app/agent.py:282`: no unit test notices when `_withdraw_write` is removed from `_withdraw_return` (tried). The return is still not written, because the pending action is gone too. The line only keeps the status in `tms_writes` honest.

10. **note** - `ai/p8/run.log` has one new line about the commit of P8. Its time and wording fit the script that runs the pieces, not the worker.

## The requirements of the SPEC

- **A1**: met. All five messages are `rto` without a conflict, and so is a line break between the words.
- **A2**: met to the letter. Its rule is the cause of finding 1.
- **A3**: met. The other phrases are unchanged and stand inside one clause.
- **B1 to B4**: met for every message that `keeps_order` recognises. See finding 1 for those it no longer recognises, and finding 2 for the crash gap.
- **C**: met for all listed messages, for the rules and for `may_confirm`. See findings 4 and 5.
- **D**: met. The test looks for a new living thread and stops the clock.
- **Rules**: `agent.py` has 763 lines and `understand.py` 470. The function length, docstring, import and `async` checks pass for both.
- **Tests**: exactly 10 new test methods, covering A1, A2, B, C and D.

## The points of VERIFY.md

1. Section A: failed, finding 1. I found no such step back in English, apart from finding 8, and none in Tamil: `ரத்து செய்ய வேண்டாம்`, `ரத்து செய்யாதீங்க` and `ரத்து வேண்டாம்` still keep the order.
2. Section B: with `do not cancel` or `cancel mat karo` no return was written afterwards in any of these orders: a failed write and the retry button; a failed write, a take over, a hand back, a yes and a retry; a refused write and a retry; a crash before the write and then `tick`; a STOP after a failed write. A new `cancel it` and `yes` after a withdrawal writes once, with a new key. The one path that does write needs a wording of finding 1.
3. Section C: of all Unicode characters outside letters, digits and spaces, only the listed punctuation, the eight emoji with their parts, and combining marks pass. Hindi and Tamil yes-words with vowel signs still work. With a fake LLM that says yes, `ok ⁉️` writes nothing (unit test).
4. Section D: with `.start()` removed, `test_the_clock_thread_is_running` fails.
5. Samples: 300 of 300.
6. Files: only allowed files changed, apart from finding 10. The older checks fail on line limits only.
7. Unit tests: real. 9 of 11 broken rules made at least one matching test fail. One survivor is finding 9. The other is the exception for U+20D0 to U+20FF at `app/understand.py:210`, which no test needs, because the keycap mark has another category. My copies lacked the `eval` folder, so two tests of `eval/run_eval.py` failed in every copy, also in the unbroken control. They are not counted.

## The findings of P8 that this piece had to resolve

- `ai/p8/VERDICT.md` 1: resolved for the messages that it names. The new rule goes too far, finding 1.
- `ai/p8/VERDICT.md` 2: resolved, both the failed write and the price question.
- `ai/p8/VERDICT.md` 3: resolved.
- `ai/p8/VERDICT.md` 4: resolved.
