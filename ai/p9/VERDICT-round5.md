VERDICT: FAIL

One finding is a must fix: a "do not cancel" that mixes the scripts, or that uses `कैंसिल` with `नहीं` or `न`, does not keep the order, although Amendment 2 asks for it. An "ok" after it writes the return. The fix is small. All findings of the earlier verdicts that had to be fixed are resolved, and sections B, C and D do what the SPEC asks.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes.
- `python3 ai/p2/check.py`: every replay line is ok, 300 of 300. It fails only on three old line limits (`understand.py`, `db.py`, `agent.py`).
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`.
- My own probes, all in memory: the committed `understand.py` against the new one on chosen and generated messages, all Unicode characters through `may_confirm`, 43 conversations against `tests/fake_tms.py`, and 7 broken rules.

"Reproduced" means that a probe showed it. A real LLM, the real TMS and PostgreSQL were not tried. All conversations ran without an LLM.

## Findings

1. **must fix** - `app/understand.py:137-138`: the cancel words and the "no" words are paired by script, so common mixes are missed (reproduced).
   - `cancel नहीं करना`, `cancel नही करो`, `cancel न करें` and `रद्द nahi karna` are `rto` with `conflict` false. After `cancel` the pattern knows only `ना` in Hindi script, and after `रद्द` it knows no Latin "no" at all.
   - `कैंसिल नहीं करना`, `कैंसिल न करें`, `कैंसल नहीं करना` and `कैंसिल ना करो` are `unclear` with `conflict` false, and `keeps_order` is false. These two cancel words are paired only with `mat` / `मत`.
   - SPEC: Amendment 2, A2 says "After the cancel word, the 'no' word may be spelled in any common way", in Latin letters and in Hindi script. A1 lists `कैंसिल` and `कैंसल` among the cancel words.
   - Effect: with a return waiting, each of `cancel नहीं करना`, `cancel न करें`, `रद्द nahi karna`, `कैंसिल नहीं करना` and `कैंसिल न करें`, followed by `ok`, writes `RTO_CONFIRMED`. After a failed write, none of them withdraws the return, and the retry button writes it. The first three also start a return on their own: the message, then `ok`, and it is written.
   - This is not a step back from P8, which missed the same messages. It is a requirement of Amendment 2 that is not met, and the harm is the one this piece exists to prevent. `कैंसिल नहीं करना` is an everyday way to write it in Hindi.
   - Suggested: one group of cancel words (`cancel|रद्द|कैंसिल|कैंसल`), then one group with all "no" words of both scripts, then the "want or take" exception. This also makes the pattern shorter. I tried it in memory: these messages keep the order with a conflict, `cancel नहीं चाहिए` stays a return, and the tests of `test_understand.py`, `test_agent.py` and `test_web.py` pass. Add some of the messages as tests.

2. **should fix** - `app/understand.py:131`: `nahi cancel` is too wide (reproduced).
   - `nahi cancel kar do`, `nahi cancel karo` and `nahi cancel it` mean "no, cancel it" when the customer leaves out the comma, which is common in chat. P8 read them as `rto`. Now they are `unclear` with a conflict, and when a return is waiting they drop it: `cancel it`, `nahi cancel kar do`, `ok` ends with no return and an `ask_again`.
   - SPEC A3 says the other phrases stay as they are, and A4 adds only the "want to cancel" phrases. The phrase came from finding 3 of `ai/p9/VERDICT-round4.md`, which suggested it without this case.
   - Nothing wrong is written, so it is not a must fix.
   - Suggested: count it only before `karna` / `karni`, or take it out.

3. **should fix** - `app/understand.py:138`: a Hindi "no" that is typed together with the verb is a step back from P8 (reproduced).
   - `रद्द नहींकरना` and `रद्द नकरें` were `unclear` with a conflict in P8, whose `रद्द न` matched the start of any word. They are now `rto` without a conflict, and `ok` writes the return. The same holds for `रद्द नको` and for `रद्द न` followed by a zero width non-joiner (U+200C).
   - VERIFY point 1 calls a step back of this kind a must fix. I rate it lower, because these are typing slips and the SPEC now names the forms of "no" as whole words.
   - Suggested: after a Hindi cancel word, accept any word that starts with `न`, with the same exception.

4. **should fix** - `app/understand.py:137`: plain returns with a mark and then "don't send" or "I did not order" are read as "keep the order" (reproduced).
   - Examples: `cancel, mat bhejo` ("cancel, do not send it"), `रद्द, मत भेजो`, `cancel, na bhejo`, `cancel, nahi mangwaya maine`, `please cancel, nahi mangta`. When a return is waiting, `cancel, mat bhejo` drops it.
   - The code follows Amendment 2 to the letter, and P8 read them the same way. Nothing is written, and an LLM would be asked because `conflict` is true. VERIFY point 1 asks for a should fix when the wording is common, and `cancel, mat bhejo` is.
   - Suggested: amend the exception with the words for "send" and "order" (`bhejo`, `bhejna`, `भेजो`, `mangwaya`, `mangta`), at least after a clause end.

5. **should fix** - `app/understand.py:75`, `app/understand.py:130-140`: other common refusals are still a plain return (reproduced).
   - `I didn't cancel`, `I didn't want to cancel`, `रद्द करना नहीं है`, `रद्द करना नहीं चाहता`, `cancel naheen karna`, `cancel matt karo` and `ரத்து செய்யவேண்டாம்` (one word) are `rto` without a conflict. I followed `I didn't cancel` and `रद्द करना नहीं है` to the end: `ok` writes the return.
   - P8 did the same and the SPEC does not name them. But `cancel karna nahi hai` keeps the order now, and its Hindi form `रद्द करना नहीं है` does not.

6. **note** - `app/agent.py:282-288`: two crashes in a row can still write a withdrawn return, because the write is marked before the pending action is dropped (from reading). This is note 4 of `ai/p9/VERDICT-round4.md`, unchanged. B5 is met.

7. **note** - `app/understand.py:136-140`: the pattern is one expression of four lines, with nested groups and two scripts. The SPEC asks for plain code that the owner can explain in an interview. The single pair of word groups suggested in finding 1 would help, and so would named parts.

8. **note** - `app/understand.py:138`, `app/understand.py:131-133`: `nai`, `cancel karna nahi`, `no need to cancel`, `do not ever cancel` and `பண்ணாத` are not in the SPEC. They are sensible and tested, but A3 says that the other phrases stay as they are, so the SPEC should name them.

9. **note** - `app/understand.py:129`: the comment says "a cancel word right after a negation", but the list now also holds "want to" and "need to" between the two.

10. **note** - `app/understand.py:139`: `cancel nahi lena hai mujhe order` and `cancel nahi chahiye, deliver karo` style messages are a return without a conflict. Amendment 1 asks for this reading of `cancel nahi lena` and `cancel nahi chahiye`.

11. **note** - `app/understand.py:215`: every white space character passes the closed list, also the separators U+0085, U+2028 and U+2029 (reproduced). None of them is a question or a refusal.

12. **note** - `tests/test_understand.py:249`: a space is missing after `"Cancel? Nahee",`, and the line is much longer than the others.

13. **note** - `ai/run_piece.sh:111` and `ai/p8/run.log:18` changed although nothing inside `ai/` may be touched. The first raises the number of rounds from 5 to 8, the second is a line about the commit of P8. Both fit the person or script that runs the pieces, not the worker, but I cannot prove who made them.

## The earlier verdicts

`ai/p9/VERDICT-round1.md` does not exist. I checked `ai/p9/VERDICT-round2.md` and `ai/p9/VERDICT-round4.md`.

- Round 2, finding 1 (must fix), polite, past and other forms: resolved. All its messages are unit tests and keep the order with a conflict.
- Round 2, finding 2 (should fix), crash between two statements: resolved. State, pending action and counter change in one `_update` at `app/agent.py:288`, and a unit test covers it.
- Round 4, finding 1 (must fix), Hindi spellings of "no" after `रद्द`: resolved for the four messages it names. Finding 3 above is what is left of the same step back.
- Round 4, finding 2 (must fix), a mark between the cancel word and the "no": resolved. All seven messages keep the order.
- Round 4, finding 3 (should fix), `I do not want to cancel` and the others it names: resolved. `nahi cancel` brought finding 2 above.
- Round 4, note 5 (words missing in the SPEC): resolved by Amendment 2. Note 11 (test name): resolved.

## The requirements of the SPEC

- **A1 (Amendment 2)**: met for every message that it names. Finding 1 covers the `कैंसिल` / `कैंसल` pairs.
- **A2 (Amendments 1 and 2)**: not met for a "no" in the other script and after `कैंसिल` / `कैंसल`, finding 1. Met for all messages that it names.
- **A3**: the old phrases still work inside one clause. Phrases were added, findings 2 and 8.
- **A4**: met.
- **B1 to B5**: met for every message that `keeps_order` recognises.
- **C**: met for all listed messages, for the rules and for `may_confirm`.
- **D**: met. The test looks for a new living thread named `ndr-clock`, and a cleanup stops the clock.
- **Rules**: `agent.py` has 764 lines and `understand.py` 474, both within the limits. The checks for function length, docstrings, imports and `async` report nothing.
- **Tests**: 16 new test methods. A1, A2, A4, the state groups of B, the failed write, C and D are covered.

## The points of VERIFY.md

1. Section A: the generated comparison with P8 found no step back beyond the readings that the SPEC asks for. The chosen messages found the slips of finding 3. Finding 1 is a gap that P8 had too. Returns read as "keep the order" are findings 2 and 4.
2. Section B: with `do not cancel`, no return was written in any of these orders: a failed write and a retry; a failed write, a take over, the message, a hand back, a yes, a retry and `tick`; the message after the hand back; a crash before the call, the message, `tick`, a yes and `tick`; a STOP before or after the message, then a retry; an insult, the message and a yes. A new `cancel it` and `yes` after a withdrawal writes exactly once. The exceptions are the wordings of findings 1, 3 and 5.
3. Section C: outside letters, marks, digits and white space, only the listed punctuation, the eight emoji and their parts pass. Every yes-word on the list still works. With a fake LLM that says yes, `ok ⁉️` writes nothing (unit test).
4. Section D: with `.start()` removed, `test_the_clock_thread_is_running` fails.
5. Samples: 300 of 300.
6. Files: in `app/` and `tests/` only the allowed files changed. See finding 13 for `ai/`. The older checks that I ran fail on line limits only.
7. Unit tests: real. Each of the 7 broken rules made at least one matching test fail, and the unbroken control passed: the clock not started, no closed list, no "want or take" exception, the pending return kept in a silent state, the write not withdrawn, the clause ends ignored, and no mark allowed between the cancel word and the "no".
