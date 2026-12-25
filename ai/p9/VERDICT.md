VERDICT: PASS

No finding is a must fix. The must fix of round 7 (a mark that touches the "no" word) is resolved, and sections B, C and D do what the SPEC asks. The most important thing left is finding 1: everyday English such as `I don't want this order cancelled` still starts a return. The code follows the phrase list of Amendment 3 there, so the SPEC has to change first.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 325 tests.
- `python3 ai/p2/check.py`: 300 of 300. It fails only on three old line limits (`understand.py`, `db.py`, `agent.py`).
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`.
- My own probes: the committed `understand.py` against the new one on about 100 messages, all Unicode characters except letters and digits through `may_confirm`, 38 conversations against `tests/fake_tms.py`, and 6 broken rules plus an unbroken control. The rules were broken in memory, not in a copy on disk.

"Reproduced" means that a probe showed it. My conversations ran without an LLM. A real LLM, the real TMS and PostgreSQL were not tried.

## Findings

1. **should fix** - `app/understand.py:137-147`: "I don't want it cancelled" is repaired only for a few exact wordings (reproduced).
   - Still `rto` with `conflict` false: `I don't want this order cancelled`, `I do not want this order cancelled`, `I do not want this to be cancelled`, `I don't want it to get cancelled`, `I don't want this cancellation`, `I did not order you to cancel`.
   - Effect, followed for `I don't want this order cancelled`, `I don't want it to get cancelled` and `I did not order you to cancel`: the message and then `ok` writes `RTO_CONFIRMED`. After a failed write, the message does not withdraw the return, and the retry button writes it.
   - Why it is not a must fix: the "no" stands inside a refusal phrase that Amendment 3 names (`don't want this`, `did not order`), and the amendment says to take that phrase out. VERIFY point 1 makes only a "no" outside those phrases a must fix. P8 read these messages the same way.
   - Suggested, not tried: amend the SPEC and drop the six `want it` / `want this` phrases from `REFUSAL_PHRASES`. Then the ten English phrases in `KEEP_PHRASES` are not needed either. The price is that `I don't want it, cancel it` becomes unsure, which writes nothing. `did not order` needs its own decision.

2. **should fix** - `app/understand.py:424-445`: `_clause_parts` was removed and written into `_parse_address`, although the SPEC allows only the described changes and Amendment 3 asks to undo the squeezing.
   - From reading, the behaviour is the same, and the 300 samples still pass. But address code is not part of this piece, and one function now does two jobs. It looks like a way to save lines. The file has 479 of 480 lines.
   - The squeezed places of round 7 (`_without_symbols`, `_is_stop_maybe`, `DAY_PHRASES`) are restored.
   - Suggested: put `_clause_parts` back. The change suggested in finding 1 would free some lines, and the needless re-wrapping of `PROMISE_PHRASES` at `app/understand.py:71` can go too.

3. **note** - `app/understand.py:144-147`: the ten English phrases in `KEEP_PHRASES` are not in the SPEC, and there are now four tuples instead of three. They came from finding 2 of `ai/p9/VERDICT-round7.md` and are sensible. The generator expression that builds them is harder to read than a plain list.

4. **note** - `app/understand.py:131-135`: keep-order wordings without a word of the lists are still a plain return (reproduced).
   - `you shouldn't cancel it`, `donot cancel`, `dnt cancel`, `cancel nahii karna`, `cancel vendam`, `cancel வேண்டாம்`, `ரத்து வேணாம்`, `ரத்து nahi`, `रद्द नकरें`.
   - I followed `you shouldn't cancel it`, `cancel vendam` and `cancel வேண்டாம்`: `ok` writes the return. VERIFY point 1 makes these a note. `shouldn't` and the Tamil forms are the ones I would add first.
   - `रद्द नकरें` kept the order in P8. Amendment 3 counts only listed words and words that start with `नह`.
   - `केंसिल नहीं करना` and `cancle mat karo` are `unclear`, but `keeps_order` is false, so from reading they do not drop a waiting return.

5. **note** - `app/understand.py:199`, `app/understand.py:363-365`: a few rare characters inside or on the "no" word still hide it (reproduced).
   - Strike-through marks (`cancel n̶a̶h̶i̶`), the keycap mark after `nahi`, U+200B or a soft hyphen inside `don't`, the apostrophes U+02B9 and U+FF07, and full-width or mathematical letters.
   - By the letter of VERIFY point 1 the combining marks come close to a must fix. I rate them a note, because a customer would hardly type them by hand and Amendment 3 speaks of punctuation. Turning marks of the ranges U+0300 to U+036F and U+20D0 to U+20FF into nothing would close most of it.

6. **note** - `app/understand.py:139`, `app/understand.py:142`: `cancel nahi chahiye, deliver karo` and `रद्द नहीं चाहिए, भेज दो` kept the order in P8 and are now a return without a conflict (reproduced). `mujhe cancellation nahi chahiye, order bhejo` is one too, as in P8. The SPEC asks for this reading of `cancel nahi chahiye`.

7. **note** - `app/understand.py:361-373`: plain returns that are now unsure (reproduced): `no, cancel it`, `nahi cancel kar do`, `cancel, I am not at home`, `I don't want the order, cancel it`, `I don't want this, canceled`. Amendment 3 accepts this on purpose, and nothing is written.

8. **note** - `app/understand.py:198-199`: the apostrophe repair stands in `_without_symbols`, so it also touches other rules. From reading, `don`t message me` is now a certain STOP, which is right, and a curly apostrophe between Latin letters of an address reaches the TMS as a plain one, which is harmless. The SPEC does not mention either.

9. **note** - `app/agent.py:280-290`: the TMS may already have the return when it is withdrawn (reproduced). The TMS accepts it, the process dies before recording that, and the customer writes `do not cancel`. The conversation is `open` with nothing pending, while the TMS has `RTO_CONFIRMED`. The SPEC does not ask for more, but a detail on the timeline would help the desk.

10. **note** - `app/agent.py:282-288`: two crashes in a row can still write a withdrawn return, because the write is marked before the pending action is dropped (from reading). This is note 8 of `ai/p9/VERDICT-round7.md`, unchanged. B5 is met.

11. **note** - `app/agent.py:287-290`: with a return waiting, `do not cancel, come tomorrow evening` gets `ask_again`, and the day and slot are lost (from reading). B1 asks for `ask_again`.

12. **note** - `app/understand.py:220-223`: the separators U+0085, U+2028 and U+2029 and marks that are not of a script, such as U+1D165 and U+E01EF, pass the closed list (reproduced). None of them is a question or a refusal.

13. **note** - `ai/run_piece.sh:111` and `ai/p8/run.log:18` changed, although nothing inside `ai/` may be touched. They raise the number of rounds from 5 to 8 and log the commit of P8. Both fit the person or script that runs the pieces, not the worker, but I cannot prove who made them.

## The earlier verdicts

`ai/p9/VERDICT-round1.md` does not exist. I checked rounds 2, 4, 5, 6 and 7.

- Round 2, finding 1 (must fix), polite, past and other forms: resolved, the messages in `ai/p9/check.py` keep the order. Finding 2 (should fix), crash between two statements: resolved at `app/agent.py:288`, with a unit test.
- Round 4, findings 1 and 2 (must fix), Hindi spellings and a mark between the two words: resolved. Finding 3 (should fix), `I do not want to cancel`: resolved.
- Round 5, finding 1 (must fix), mixed scripts and `कैंसिल` / `कैंसल`: resolved. Findings 2 and 4 (should fix), returns read as "keep the order": replaced by Amendment 3, which accepts that reading. Findings 3 and 5 (should fix), typing slips and other refusals: resolved, except `रद्द नकरें` (finding 4 above), which Amendment 3 leaves out.
- Round 6, finding 1 (must fix), `Cancel? Nahi bhejo`: resolved. Finding 2 (should fix), other refusals: resolved in English, Hindi and Hinglish. Its forms with `cancel` and a Tamil "no" are a return again, because Amendment 3 keeps Tamil at five phrases. Finding 3 (should fix): replaced by Amendment 3.
- Round 7, finding 1 (must fix), a mark or another apostrophe at the "no" word: resolved. The messages it names that I tried again, 14 of them, keep the order with a conflict. For `do *not* cancel`, `cancel nahi‼️`, `don`t cancel` and `Cancel? No—deliver it`, neither an `ok` nor a retry after a failed write writes anything.
- Round 7, finding 2 (should fix), `I don't want it cancelled`: resolved for the wordings it names, not for their close relatives, finding 1 above.
- Round 7, finding 3 (should fix), squeezed lines: resolved for the places it names. A new one is finding 2 above.
- Round 7, finding 4 (should fix), Tamil wider than the SPEC: resolved, exactly the five phrases of the SPEC are left, and `Cancel. வேண்டாம்` is a return again.

## The requirements of the SPEC

- **A (Amendment 3)**: met. Every message that it names has the right result, every listed "no" word works before and after the cancel word, and no listed refusal phrase counts as a "no".
- **Code shape**: `keeps_order` has 13 lines, and the old names are gone. See findings 2 and 3.
- **B1 to B5**: met for every message that `keeps_order` recognises.
- **C**: met for all listed messages, for the rules and for `may_confirm`.
- **D**: met. The test looks for a new living thread named `ndr-clock`.
- **Rules**: `agent.py` has 764 lines and `understand.py` 479, both within the limits. The checks for function length, docstrings, imports and `async` pass for both.
- **Tests**: 20 new test methods. Each group of Amendment 3, the state groups of B, the failed write, C and D are covered.

## The points of VERIFY.md

1. Section A: passed. I found no message with a listed "no" outside the refusal phrases that is a plain return, apart from the rare characters of finding 5. A reader can follow `keeps_order` without regular expressions: turn marks into spaces, take the refusal phrases out, then look for a "no" and a cancel word. The one line that needs explaining is the use of `unicodedata.category`.
2. Section B: with `do not cancel`, no return was written in any of 12 orders: a waiting return; a failed write, a retry, a yes and `tick`; a failed write and a take over, with the message before and after the hand back; a crash before the call and then `tick`, also after a restart and with a take over; a STOP before and after the message; an insult; a handoff after silence. Three controls did write exactly once, as they must, among them a new `cancel it` and `yes` after a withdrawal.
3. Section C: outside letters, digits, spaces and combining marks, only the listed punctuation, the eight emoji with their parts and the separators of finding 12 pass. Every yes-word on the list still works, also in Hindi and Tamil. With a fake LLM that says yes, `ok ⁉️` writes nothing (unit test).
4. Section D: with the start of the clock turned off, `test_the_clock_thread_is_running` fails, and only that test.
5. Samples: 300 of 300.
6. Files: in `app/` and `tests/` only the allowed files changed. See finding 13 for `ai/` and finding 2 for a change that was not described. The P2 and P8 checks fail on line limits only.
7. Unit tests: real. Each of the 6 broken rules made at least one matching test fail, and the control passed: the clock not started, no refusal phrases, no closed list, no keep phrases, the write not withdrawn, and the return not dropped.
