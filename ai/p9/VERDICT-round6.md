VERDICT: FAIL

One finding is a must fix: the new exception for "do not send the parcel" also catches `Cancel? Nahi bhejo` ("Cancel? No, send it"). P8 kept the order there. Now it is a plain return, and an "ok" after it writes the return. The must fix findings of all earlier verdicts are resolved, and sections B, C and D do what the SPEC asks.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 325 tests.
- `python3 ai/p2/check.py`: 300 of 300. It fails only on three old line limits (`understand.py`, `db.py`, `agent.py`).
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`.
- My own probes, in memory: the committed `understand.py` against the new one on about 150 chosen messages, all Unicode characters through `may_confirm`, and 47 conversations against `tests/fake_tms.py`.

Not run: VERIFY points 4 and 7 ask to break rules in a copy and see tests fail. The permission mode of this session refused both forms of that script that I tried. I judged these two points by reading only.

"Reproduced" means that a probe showed it. A real LLM, the real TMS and PostgreSQL were not tried. The conversations ran without an LLM, except one with a fake LLM that always says yes.

## Findings

1. **must fix** - `app/understand.py:136`, `app/understand.py:140`: `NOT_ABOUT_PARCEL` turns "Cancel? No, send it" into a return (reproduced).
   - `Cancel? Nahi bhejo`, `cancel? nahi bhejna hai` and `रद्द? नहीं भेजो` are `rto` with `conflict` false. P8 read them as `unclear` with a conflict. `Cancel? Nahi bhejo kal` ("No, send it tomorrow") was `reattempt` in P8 and is now `rto` with a conflict.
   - `nahi bhejo` can mean "do not send" or, with the comma left out, "no, send it". After `Cancel?` the second reading is natural, and with `kal` it is the likely one. With the comma, `Cancel? Nahi, bhejo` keeps the order.
   - Effect, for each of these four messages: the message and then `ok` writes `RTO_CONFIRMED`. The same happens when a return is already waiting. After a failed write the message does not withdraw the return, and the retry button writes it.
   - SPEC: A1 of Amendment 2 lets a "no" after a clause end keep the order, and names one exception, "want or take". This second exception is not in the SPEC. It came from finding 4 of `ai/p9/VERDICT-round5.md`, which suggested amending the SPEC and did not see this case. VERIFY point 1 calls a lost keep-order message of P8 a must fix.
   - Suggested: for the words for "send" (`bhejo`, `bhejna`, `भेजो`, `भेजना`), do not apply the exception after `nahi` / `नहीं` and their spellings. `mat bhejo` and `na bhejo` can stay a return, so the present tests need no change. The words for "ordered" (`mangwaya`, `mangta`, ...) can stay as they are. An ambiguous message then falls on the side that writes nothing. I have not tried this change. Add the four messages as tests, and name the exception in the SPEC.

2. **should fix** - `app/understand.py:129-141`: other common refusals are still a plain return without a conflict (reproduced).
   - The English "no" after the cancel word: `Cancel? No`, `Cancel? No, deliver it`.
   - A word between the two: `cancel order mat karo`, `cancel order nahi karna`, `cancel karo mat`.
   - The other order: `mat karo cancel`, `nahi karna cancel`, `never want to cancel`.
   - Tamil: `cancel பண்ணாதீங்க`, `cancel வேண்டாம்`, `cancel செய்ய வேண்டாம்`, `ரத்து செய்யக்கூடாது`. The Latin `cancel` is never paired with a Tamil "no".
   - I followed `Cancel? No, deliver it`, `cancel order mat karo` and `cancel பண்ணாதீங்க` to the end: `ok` writes the return, and after a failed write the retry button writes it.
   - P8 read all of them the same way and the SPEC does not name them, so this is not a failure of this piece. The harm is the same as in finding 1. `Cancel? No` and the Tamil forms are the ones I would add first.

3. **should fix** - `app/understand.py:136`: some common plain returns with a mark are still read as "keep the order" (reproduced).
   - Examples: `Cancel. Nahi order kiya maine`, `cancel, nahi order kiya`, `Cancel. Nahi mangwana`, `cancel, nahi rakhna`, `cancel, mat lao`.
   - With a return waiting, such a message drops it. Nothing wrong is written, and P8 did the same. This is what is left of finding 4 of `ai/p9/VERDICT-round5.md`, whose own examples are all resolved.
   - Suggested: add `order` and `mangwana` to the words of the exception.

4. **note** - `app/understand.py:138`: `न\S*` accepts every Hindi word that starts with `न`, not only forms of "no" (reproduced).
   - `cancel नंबर गलत` and `cancel. नाम रवि` were `rto` in P8 and are now "keep the order". `रद्द, नया मंगाऊंगा` was read that way in P8 too.
   - Amendment 2 says "any word that starts with `न` and is a form of no". Nothing is written, and such messages are rare.

5. **note** - `app/understand.py:128-142`: the rule is hard to explain in an interview.
   - It is one expression built from four named parts, with a negative lookahead inside another. The comment on "mat bhejo" stands at the end of the `CANCEL_WORD` line, although it belongs to the line after it.
   - The named parts are better than in the round before. Moving the parcel exception into a small function with its own docstring would help.

6. **note** - `app/understand.py:87`: a space is missing in `("tomorrow", 1),("tmrw", 1)`, and two lists were packed closer together. The file has exactly 475 lines, so it was squeezed to fit its limit. A fix of finding 1 needs to save a line or change a line in place.

7. **note** - `tests/test_understand.py:250`: a space is missing in `"order cancel nahi","order cancel nahi, deliver it"`.

8. **note** - `app/understand.py:130-133`, `app/understand.py:138`, `app/understand.py:141`: the lists hold phrases that the SPEC does not name, such as `no need to cancel`, `did not cancel`, `nahi cancel karna`, `naheen`, `matt` and `பண்ணாத`. They are sensible and earlier verdicts asked for them, but A3 says that the other phrases stay as they are.

9. **note** - `app/agent.py:282-288`: two crashes in a row can still write a withdrawn return, because the write is marked before the pending action is dropped (from reading). This is note 6 of `ai/p9/VERDICT-round5.md`, unchanged. B5 is met.

10. **note** - `app/agent.py:280-290`: the TMS may already have the return when it is withdrawn, after a timeout or a crash (from reading). The desk then sees only `RETURN_WITHDRAWN`. Earlier verdicts noted it, and the SPEC does not ask for more.

11. **note** - `app/agent.py:287-290`: with a return waiting, `do not cancel, come tomorrow evening` gets `ask_again`, and the day and slot are lost (reproduced). B1 asks for `ask_again`.

12. **note** - `app/understand.py:216`: the separators U+0085, U+2028 and U+2029 pass the closed list as white space (reproduced). None of them is a question or a refusal.

13. **note** - `ai/run_piece.sh:111` and `ai/p8/run.log:18` changed, although nothing inside `ai/` may be touched. The first raises the number of rounds from 5 to 8, the second is a line about the commit of P8. Both fit the person or script that runs the pieces, not the worker, but I cannot prove who made them.

## The earlier verdicts

`ai/p9/VERDICT-round1.md` does not exist. I checked `VERDICT-round2.md`, `VERDICT-round4.md` and `VERDICT-round5.md`.

- Round 2, finding 1 (must fix), polite, past and other forms: resolved. Its messages are unit tests, and those I tried again keep the order.
- Round 2, finding 2 (should fix), crash between two statements: resolved. State, pending action and counter change in one `_update` at `app/agent.py:288`, and a unit test covers it.
- Round 4, finding 1 (must fix), Hindi spellings of "no": resolved, all four messages are in `ai/p9/check.py`.
- Round 4, finding 2 (must fix), a mark between the cancel word and the "no": resolved for all seven messages. Finding 1 above is a new hole in the same rule.
- Round 4, finding 3 (should fix), `I do not want to cancel` and others: resolved.
- Round 5, finding 1 (must fix), mixed scripts and `कैंसिल` / `कैंसल`: resolved. All eight messages keep the order with a conflict. `cancel नहीं करना`, `कैंसिल न करें` and `रद्द nahi karna` write nothing after an `ok`, and nothing after a failed write and a retry.
- Round 5, finding 2 (should fix), `nahi cancel` too wide: resolved. `nahi cancel kar do`, `nahi cancel karo` and `nahi cancel it` are `rto` again.
- Round 5, finding 3 (should fix), a "no" typed together with the verb: resolved for all four messages.
- Round 5, finding 4 (should fix), "cancel, do not send": resolved for its five messages, but the fix brought finding 1 above.
- Round 5, finding 5 (should fix), other refusals: resolved for all seven messages.

## The requirements of the SPEC

- **A1 (Amendment 2)**: met for every message that it names. Not met for `Cancel? Nahi bhejo` and the like, finding 1.
- **A2 (Amendments 1 and 2)**: met for every spelling that it names, in both scripts and after all four cancel words.
- **A3**: the old phrases still work inside one clause. Phrases were added, finding 8.
- **A4**: met.
- **B1 to B5**: met for every message that `keeps_order` recognises.
- **C**: met for all listed messages, for the rules and for `may_confirm`.
- **D**: met from reading. The test looks for a new living thread named `ndr-clock`, and a cleanup stops the clock.
- **Rules**: `agent.py` has 764 lines and `understand.py` 475, both within the limits. The checks for function length, docstrings, imports and `async` pass for both.
- **Tests**: 20 new test methods. A1, A2, A4, the state groups of B, the failed write, C and D are covered.

## The points of VERIFY.md

1. Section A: failed, finding 1. I found no step back in Tamil. `do not... cancel` and `do not, cancel` are returns now, which A1 asks for. Returns read as "keep the order" are findings 3 and 4.
2. Section B: with `do not cancel`, no return was written in any of these orders: a failed write and a retry; a failed write, a take over, the message, a hand back, a yes, a retry and `tick`; the same with the message after the hand back; a refused write and a retry; a crash before the write, the message, `tick`, a yes and `tick`; a STOP before or after the message; an insult, the message, a yes and a retry; a handoff after silence, the message, a yes and a retry. A new `cancel it` and `yes` after a withdrawal writes exactly once. The exceptions are the wordings of findings 1 and 2.
3. Section C: outside letters, digits, spaces and combining marks, only the listed punctuation, the eight emoji with their parts and the separators of finding 12 pass. Every yes-word on the list still works, also in Hindi and Tamil. With a fake LLM that says yes, `ok ⁉️`, `ok ◽` and `ok #️⃣` write nothing.
4. Section D: not tried, see "Not run". From reading, without `.start()` at `app/web.py:311` no thread exists and `test_the_clock_thread_is_running` must fail. `ai/p9/VERDICT-round5.md` reports that it did.
5. Samples: 300 of 300.
6. Files: in `app/` and `tests/` only the allowed files changed. See finding 13 for `ai/`. The P2 and P8 checks fail on line limits only.
7. Unit tests: not tried, see "Not run". From reading, the new tests assert intents, conflicts, states, events and TMS bookings, so they are real tests. None of them covers `nahi bhejo`, which is why finding 1 passes.
