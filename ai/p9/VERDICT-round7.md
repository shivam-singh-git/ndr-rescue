VERDICT: FAIL

One finding is a must fix: when a mark that the word splitter does not know touches the "no" word, as in `do *not* cancel`, the message is still a plain return, and an "ok" after it writes the return. Amendment 3 says that punctuation plays no part, and VERIFY point 1 calls such a message a must fix. P8 read these messages the same way, so it is a gap in the new rule, not a step back. All must fix findings of the earlier verdicts are resolved, and sections B, C and D do what the SPEC asks.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 322 tests.
- `python3 ai/p2/check.py`: fails only on three old line limits (`understand.py`, `db.py`, `agent.py`), so the replay of the 300 samples passes.
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`.
- My own probes: the committed `understand.py` against the new one on about 80 messages, all Unicode characters through `may_confirm`, 19 conversations against `tests/fake_tms.py`, and 5 broken rules.

The session refused my script that breaks rules in copies on disk, so I broke them in memory instead. It also refused a longer conversation script, so I ran a shorter one. "Reproduced" means that a probe showed it. A real LLM, the real TMS and PostgreSQL were not tried. My conversations ran without an LLM.

## Findings

1. **must fix** - `app/understand.py:149`, `app/understand.py:359-367`: a "no" word that touches an unlisted mark is not seen (reproduced).
   - These are `rto` with `conflict` false: `please do *not* cancel`, `cancel *mat* karo`, `_not_ cancel`, `Cancel? No—deliver it`, `cancel nahi–deliver karo`, `cancel nahi‼️`, `Cancel NAHI‼️`, `cancel nahi⁉️`, `cancel nahi~`, `cancel nahi&deliver karo`, `'not' cancel`, and `cancel nahi` followed by the invisible U+200B or U+200E.
   - Other apostrophes break `don't` in the same way: ``don`t cancel``, `don‘t cancel`, `don′t cancel`, `don´t cancel`.
   - Cause: `WORD_SEPARATORS` is a short list of marks, so the word becomes `*not*` or `nahi‼` and is not in `CANCEL_NO_WORDS`. `*not*` is how a chat user types bold, and phones turn `--` into `—`.
   - Effect: I followed `please do *not* cancel`, `Cancel? No—deliver it`, `cancel nahi‼️` and ``don`t cancel``. With each, the message and then `ok` writes `RTO_CONFIRMED`. After a failed write, the message does not withdraw the return, and the retry button writes it. As `conflict` is false, the LLM is not asked.
   - The same marks around the cancel word, such as `do not *cancel*`, give `unclear` with `conflict` false and `keeps_order` false. From reading, a waiting return is then not dropped.
   - Suggested, not tried: inside `keeps_order`, first turn the other apostrophes into `'`, then turn every character that is not a letter, a combining mark, a digit or an apostrophe into a space, and strip `'` from the ends of the words. Drop invisible characters as is done for U+200C. This needs no longer list of marks. Add some of the messages as tests.

2. **should fix** - `app/understand.py:137-142`: `I don't want it cancelled` is a plain return (reproduced, also as `I do not want it cancelled` and `I don't want this cancelled`).
   - `don't want it` and `do not want this` are taken out as refusal phrases, so no "no" word is left. The message and then `ok` writes the return, and after a failed write the retry button writes it.
   - The code follows the phrase list of Amendment 3 to the letter, and P8 read it the same way, so it is not a failure of this piece. But it is everyday English for "do not cancel".
   - Suggested: amend the SPEC so that the "want it" and "want this" phrases do not count when the next word starts with `cancel`, or take them out of the list. Without them, `I don't want it, cancel` becomes unsure, which writes nothing.

3. **should fix** - `app/understand.py:88`, `app/understand.py:196-198`, `app/understand.py:264-267`: the squeezing of lines is not fully undone, although Amendment 3 asks for it.
   - Compared with the committed file, `_without_symbols` is still one dense expression instead of a loop, `_is_stop_maybe` is one long line with the name `w`, and two rows of `DAY_PHRASES` are still joined. The file has exactly 480 lines.
   - The missing spaces of notes 6 and 7 of `ai/p9/VERDICT-round6.md` are repaired.

4. **should fix** - `app/understand.py:144-147`: the Tamil rule was widened, although Amendment 3 says "Tamil stays as it is today" and names five phrases.
   - `cancel வேண்டாம்` and the forms with `செய்யக்கூடாது` were added. They came from finding 2 of `ai/p9/VERDICT-round6.md` and are sensible, but the SPEC does not name them.
   - One plain return changed: `Cancel. வேண்டாம்` ("Cancel. I do not want it") was `rto` in P8 and is now `unclear` with a conflict (reproduced). Nothing is written.
   - Suggested: name the added phrases in the SPEC, or take them out.

5. **note** - `app/understand.py:130-135`: keep-order wordings without a word of the lists.
   - Still `rto` without a conflict (reproduced): `cancel nahii karna`, `cancel nahiii`, `dnt cancel`, `cancel panna vendam`, `cancel vendam`, `ரத்து வேணாம்`, `ரத்துசெய்ய வேண்டாம்`. After `cancel vendam`, an `ok` writes the return.
   - Other spellings of the cancel word, such as `केंसिल नहीं करना`, `कैन्सिल मत करो` and `cancle mat karo`, are `unclear` without a conflict, so from reading they do not drop a waiting return.
   - VERIFY point 1 makes these a note. Tamil in Latin letters is the first I would add.

6. **note** - `app/understand.py:357-367`: plain returns that are now unsure (reproduced): `I don't want the order, cancel it`, `I don't need it, cancel`, `cancel, not needed`, `cancel, I am not at home`, `nahi cancel kar do`, `naheen chahiye cancel`. Amendment 3 accepts this on purpose, and nothing is written.

7. **note** - `app/understand.py:139`: `cancel nahi chahiye, deliver karo` was "keep the order" in P8 and is now a return without a conflict (reproduced). The SPEC asks for this reading of `cancel nahi chahiye`.

8. **note** - `app/agent.py:282-288`: two crashes in a row can still write a withdrawn return, because the write is marked before the pending action is dropped (from reading). This is note 9 of `ai/p9/VERDICT-round6.md`, unchanged. B5 is met.

9. **note** - `app/agent.py:280-290`: the TMS may already have the return when it is withdrawn, after a timeout or a crash (from reading). The desk then sees only `RETURN_WITHDRAWN`. The SPEC does not ask for more.

10. **note** - `app/agent.py:287-290`: with a return waiting, `do not cancel, come tomorrow evening` gets `ask_again`, and the day and slot are lost (from reading). B1 asks for `ask_again`.

11. **note** - `app/understand.py:216`: the separators U+0085, U+2028 and U+2029 pass the closed list as white space (reproduced). None of them is a question or a refusal.

12. **note** - `ai/run_piece.sh:111` and `ai/p8/run.log:18` changed, although nothing inside `ai/` may be touched. They raise the number of rounds from 5 to 8 and log the commit of P8. Both fit the person or script that runs the pieces, not the worker, but I cannot prove who made them.

## The earlier verdicts

`ai/p9/VERDICT-round1.md` does not exist. I checked `VERDICT-round2.md`, `VERDICT-round4.md`, `VERDICT-round5.md` and `VERDICT-round6.md`.

- Round 2, finding 1 (must fix), polite, past and other forms: resolved. The messages that `ai/p9/check.py` holds keep the order, and the new rule has no exception that the others could fall into.
- Round 2, finding 2 (should fix), crash between two statements: resolved at `app/agent.py:288`, with a unit test.
- Round 4, findings 1 and 2 (must fix), Hindi spellings and a mark between the two words: resolved for every message they name. Finding 1 above concerns marks that touch the "no" word.
- Round 4, finding 3 (should fix), `I do not want to cancel` and others: resolved.
- Round 5, finding 1 (must fix), mixed scripts and `कैंसिल` / `कैंसल`: resolved.
- Round 5, findings 2 and 4 (should fix), `nahi cancel karo` and `cancel, mat bhejo` read as "keep the order": replaced by Amendment 3, which accepts this reading.
- Round 5, findings 3 and 5 (should fix), a "no" typed together with the verb, and other refusals: resolved for the `नह` words, `नको`, U+200C, `I didn't cancel`, `naheen`, `matt` and `செய்யவேண்டாம்`. `रद्द नकरें` is not covered, because Amendment 3 counts only words that start with `नह` or are listed (from reading).
- Round 6, finding 1 (must fix), `Cancel? Nahi bhejo`: resolved. The exception is gone and the messages are tests.
- Round 6, finding 2 (should fix), other refusals: resolved, also in Tamil. See finding 4 above.
- Round 6, finding 3 (should fix), plain returns read as "keep the order": replaced by Amendment 3.

## The requirements of the SPEC

- **A (Amendment 3)**: every message that it names has the right result. Not met for "punctuation plays no part", finding 1. Tamil was widened, finding 4.
- **Code shape**: `keeps_order` has 11 lines and the old names are gone. The word lists are three tuples, plus one for Tamil. The squeezing is only partly undone, finding 3.
- **B1 to B5**: met for every message that `keeps_order` recognises.
- **C**: met for all listed messages, for the rules and for `may_confirm`.
- **D**: met. The test looks for a new living thread named `ndr-clock`, and a cleanup stops the clock.
- **Rules**: `agent.py` has 764 lines and `understand.py` 480, both within the limits.
- **Tests**: 322 tests, against 305 before this piece. Each group of Amendment 3, the state groups of B, the failed write, C and D are covered.

## The points of VERIFY.md

1. Section A: failed, finding 1. A reader can follow `keeps_order` without regular expressions: take the refusal phrases out, then look for a "no" word and a cancel word. The one thing hidden from that reader is the list of marks in `WORD_SEPARATORS`, and that is where finding 1 sits.
2. Section B: with `do not cancel`, no return was written in any of these orders: a failed write, a retry, a yes and `tick`; a failed write, a take over, the message, a hand back, a yes and a retry; the same with the message after the hand back; a crash before the write, the message, `tick`, a yes and `tick`; a STOP before or after the message, then a retry. A new `cancel it` and `yes` after a withdrawal writes exactly once. The exceptions are the wordings of findings 1, 2 and 5.
3. Section C: outside letters, digits, spaces and combining marks, only the listed punctuation, the eight emoji with their parts and the separators of finding 11 pass. Every yes-word on the list still works, also in Hindi and Tamil. With a fake LLM that says yes, `ok ⁉️` writes nothing (unit test).
4. Section D: with the start of the clock turned off in memory, `test_the_clock_thread_is_running` fails.
5. Samples: they still replay, see "What was run".
6. Files: in `app/` and `tests/` only the allowed files changed. See finding 12 for `ai/`. The P2 and P8 checks fail on line limits only.
7. Unit tests: real. Each of the 5 broken rules made at least one matching test fail, and the unbroken control passed: no refusal phrases, no closed list, the clock not started, the write not withdrawn, and no Tamil phrases. No test has a mark that touches the "no" word, which is why finding 1 passes.
