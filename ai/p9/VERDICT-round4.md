VERDICT: FAIL

Two findings are a must fix. In both, a message that P8 read as "do not cancel" is now a plain return, and an "ok" after it writes the return. VERIFY point 1 calls that a must fix. Finding 1 is a gap in the code. Finding 2 follows the letter of SPEC A1, so the SPEC needs an amendment together with the code. Everything the earlier verdict named is resolved, and sections B, C and D do what the SPEC asks.

What was run:

- `python3 ai/p9/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 318 tests.
- `python3 ai/p2/check.py`: 300 of 300. It fails only on three old line limits (`understand.py`, `db.py`, `agent.py`).
- `python3 ai/p8/check.py`: fails only on its old line limit for `understand.py`. It runs the P7 check, which it reports as passing apart from line limits.
- My own probes: P8's phrase list against the new rule on generated messages, all Unicode characters through `may_confirm`, 22 conversations against `tests/fake_tms.py`, and 7 broken rules, applied in memory instead of in a copy on disk.

"Reproduced" means that a probe showed it. For "P8 kept the order" I used P8's phrase list, taken from the committed file, with today's helper functions, which this piece did not change. A real LLM, the real TMS and PostgreSQL were not tried.

## Findings

1. **must fix** - `app/understand.py:136`: common Hindi spellings of "no" are no longer recognised after `रद्द` (reproduced).
   - `रद्द नहीँ करना`, `रद्द नहि करना`, `रद्द नहिं करो` and `रद्द नाही करो` are now `rto` with `conflict` false. P8 kept the order, because its `रद्द न` matched the start of any such word. The new pattern needs the whole word and lists only `न`, `ना`, `नही` and `नहीं`.
   - `नहीँ` (with a chandrabindu instead of a dot) is a common way to type `नहीं`.
   - Effect, without an LLM: the customer writes `रद्द नहीँ करना`, gets the cancel question, answers `ok`, and the TMS has `RTO_CONFIRMED`. After a failed return write the message does not withdraw it, and the retry button writes it. As `conflict` is false, the LLM is not asked either.
   - Nothing in the SPEC asks for this step back.
   - Suggested: accept these spellings too, or any word that starts with `न` followed by the same "want or take" exception. Add `रद्द नहीँ करना` and `रद्द नहि करना` as tests.

2. **must fix** - `app/understand.py:138`, `app/understand.py:354-358`: "Cancel? No, don't" is read as a return when a mark stands after the cancel word (reproduced).
   - `Cancel? Nahi karna`, `Cancel? Nahi`, `cancel, mat karo`, `Cancel. Mat karo`, `order cancel, nahi karna`, `रद्द, मत करो` and `रद्द, नहीं करना` are now `rto` with `conflict` false. P8 kept the order for all of them. The ones with `mat` / `मत` worked through the phrases `cancel mat` and `रद्द मत`.
   - Effect: the agent asks "shall we cancel?", the customer writes `Cancel? Nahi karna`, gets the same question again, writes `ok`, and the return is written. After a failed write, `cancel, mat karo` does not withdraw it and the retry button writes it.
   - A1 says a phrase counts only inside one clause, so the code does what the SPEC says. The five examples of A1 all have `chahiye`, `lena` or `चाहिए` after the "no", or the "no" before the cancel word. None of them needs this step back.
   - Suggested: amend A1. The phrases that start with the cancel word (`cancel nahi`, `cancel mat`, `रद्द न`, `रद्द मत`, ...) may cross a clause end, with the "want or take" exception of A2. The phrases that start with the "no" (`not cancel`, `do not cancel`, `mat cancel`) stay inside one clause, for `I will not. Cancel it`.
   - I tried this together with finding 1 in memory: every return and every keep-order message in `ai/p9/check.py` keeps its result, and the messages above that I tried are no longer a return.

3. **should fix** - `app/understand.py:75`, `app/understand.py:130-137`: `I do not want to cancel` is a plain return (reproduced: then `ok`, and the return is written).
   - The same holds for `no need to cancel`, `do not ever cancel`, `cancel karna nahi hai`, `nahi cancel karna`, `cancel nai karna` and `ரத்து பண்ணாதீங்க`.
   - This is older than P9: P8's list does not hold these either, and A3 says the other phrases stay as they are. So it is not a failure of this piece. But `I do not want to cancel` is very common English, and the harm is the same as in findings 1 and 2.
   - Suggested: add at least `want to cancel` after a negation, `need to cancel` after `no`, and `nahi cancel`, in this amendment or the next piece.

4. **note** - `app/agent.py:282-288`: two crashes in a row can still write a withdrawn return (reproduced).
   - The customer says yes and the process dies during the write. Then `do not cancel` arrives and the process dies between `_withdraw_write` and `_update`. The pending action is still there and open, so a later `yes` runs `_execute`, `add_write` turns the withdrawn row back to pending, and the TMS gets the return.
   - It needs two crashes and a new yes, and a plain `no` has the same order at `app/agent.py:397-398`. B5 is met. Dropping the pending action first and marking the write afterwards would close it.

5. **note** - `app/understand.py:137`: the exception holds five words that Amendment 1 does not list: `leni`, `lene`, `चाहिये`, `लेनी` and `लेने`.
   - They are spellings or forms of the listed words, and I found no common keep-order message that they break. But the amendment names a closed list and puts unknown words on the side that writes nothing, so the SPEC should name them.

6. **note** - `app/understand.py:137`: `mujhe order cancel nahi chahiye, deliver karo` ("I do not want the order cancelled, deliver it") is a return without a conflict (reproduced). Amendment 1 asks for exactly this reading of `cancel nahi chahiye`. A message that also asks for delivery is worth a conflict one day.

7. **note** - `app/understand.py:136`: `please cancel na` and `cancel nahi kar sakte kya` are plain requests or questions that are read as "keep the order". The SPEC asks for it, and nothing is written.

8. **note** - `app/agent.py:280-290`: the TMS may already have the return when it is withdrawn, after a timeout or a crash. The customer reads "no problem" and the desk sees only `RETURN_WITHDRAWN`. This is note 3 of the earlier verdict. The SPEC does not ask for more.

9. **note** - `app/agent.py:287-290`: with a return waiting, `do not cancel, come tomorrow evening` gets `ask_again`, and the day and slot are lost (from reading). P8 did the same, and B1 asks for `ask_again`.

10. **note** - `app/understand.py:208-212`: some marks that are not of a script still pass, such as U+E0100 and U+0338 (from reading), and so do the line separators U+0085, U+2028 and U+2029 (reproduced). None of them is a question or a refusal.

11. **note** - `tests/test_understand.py:247`: the name `test_short_phrases_before_kar_or_at_the_end` describes the old A2 rule. After Amendment 1 the rule is "before any word but want or take".

12. **note** - `ai/p8/run.log:18` has one new line about the commit of P8. Its wording fits the script that runs the pieces, not the worker.

## The earlier verdict

`ai/p9/VERDICT-round1.md` does not exist. `ai/p9/VERDICT-round2.md` is the only earlier verdict, and it says itself that there was none before it.

- Finding 1 (must fix), polite, past and other forms: resolved. All the messages it names are unit tests now and keep the order with a conflict. After a failed write, `cancel na kijiye` withdraws the return and the retry writes nothing (`ai/p9/check.py`).
- Finding 2 (should fix), the crash between two statements: resolved. State, pending action and counter change in one `_update` at `app/agent.py:288`. When I took the state out of that statement, `test_a_crash_while_dropping_the_return_leaves_no_open_question` failed.
- Note 7, `nahin` and `naa`: resolved.
- Note 9, no test for the withdrawn write: resolved by `test_the_failed_write_of_a_return_is_marked_withdrawn`, which fails when `_withdraw_write` is taken out.

## The requirements of the SPEC

- **A1**: met to the letter. The five messages are `rto` without a conflict. See finding 2 for what the rule costs.
- **A2 (Amendment 1)**: met for every message and spelling that it names. See findings 1 and 5.
- **A3**: met. The other phrases are unchanged.
- **B1 to B4**: met for every message that `keeps_order` recognises.
- **B5**: met.
- **C**: met for all listed messages, for the rules and for `may_confirm`.
- **D**: met. The test looks for a new living thread named `ndr-clock`, and the clock is stopped by a cleanup.
- **Rules**: `agent.py` has 764 lines and `understand.py` 471. The checks for function length, docstrings, imports and `async` pass.
- **Tests**: 13 new test methods. A1, A2, each state group of B, the failed write, C and D are covered.

## The points of VERIFY.md

1. Section A: failed, findings 1 and 2. I found no step back in the Tamil phrases that I tried inside one clause.
2. Section B: with `do not cancel`, no return was written in any of these orders: a failed write and a retry; a failed write, a take over, the message, a hand back, a yes and a retry; the same with the message after the hand back; a refused write and a retry; a STOP before or after the message; abuse and then the message; a crash before the call, the message, `tick`, a yes and `tick` again. A new `cancel it` and `yes` after a withdrawal writes exactly once. The exceptions are finding 4 and the wordings of findings 1 to 3.
3. Section C: outside letters, digits, spaces and combining marks, only the listed punctuation, the eight emoji with their parts and the separators of finding 10 pass. Every Hindi and Tamil yes-word still works. With a fake LLM that says yes, `ok ⁉️` writes nothing (unit test).
4. Section D: with the `start` of the clock turned off, `test_the_clock_thread_is_running` fails.
5. Samples: 300 of 300.
6. Files: only the allowed files changed, apart from finding 12. The older checks that I ran fail on line limits only.
7. Unit tests: real. Each of the 7 broken rules made at least one matching test fail: the clock not started, no clauses, no "want or take" exception, no closed list, the write not withdrawn, no `RETURN_WITHDRAWN` event, and the state left out of the one statement. My probe switched logging off, so four tests that read the log failed in the unbroken control too. They are not counted.
