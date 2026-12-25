VERDICT: PASS

No finding is a must fix. Four are should fix; three of those can lead to a write that the customer did not clearly ask for.

What was run:

- `python3 ai/p6/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: 242 tests, OK.
- `ai/p1/check.py` and `ai/p4/check.py`: PASS.
- `ai/p2/check.py` and `ai/p3/check.py`: fail only on their old line limits (P3 also repeats the P2 result).
- `eval/run_eval.py --pack pack`: overall 100.0%, 300 of 300.
- My own probes against `tests/fake_tms.py`, and 16 broken rules plus a control run. The rules were broken in memory only, so no project file was changed. The scripts are outside the repo.

"Reproduced" means that a probe showed it. The real TMS, a real LLM and PostgreSQL were not tried.

## Findings

1. **should fix** - `app/understand.py:68-72`, `app/understand.py:337-338`, `app/agent.py:287-288`: "do not cancel" is answered with an offer to cancel, and the next yes returns the order (reproduced).
   - `do not cancel, come tomorrow` and `cancel mat karo` get "We will cancel this delivery and return the order to the seller. Shall we?". `yes` then writes the RTO.
   - This happens whenever there is no LLM answer. In an `ADDRESS_ISSUE` conversation it now happens with a working LLM too, because E3.3 stops the call.
   - The yes answers a clear question, and the SPEC does not say what the rules alone should do here, so this is not a must fix. But E2 itself says that the contest's customers send "Yes, correct" whatever we said.
   - Suggested: when `KEEP_ORDER_PHRASES` matches, do not return `rto`. Return `reattempt` when a time is named, else `unclear`.

2. **should fix** - `app/understand.py:173-180`, `app/understand.py:252-263`: a yes-word next to a thumbs down or a cross confirms (reproduced).
   - `ok 👎` and `yes ❌` wrote to the TMS after all four kinds of question, including the RTO.
   - The code follows the letter of A1, which drops every emoji. The message contradicts itself, so it is not a clear yes (VERIFY point 2).
   - Suggested: a message that holds a symbol of `NO_SYMBOLS` is never a `yes`.

3. **should fix** - `app/agent.py:251-253`: a yes to the new `stop_hint` confirms the older pending action (reproduced).
   - `cancel the order`, `message nahi chahiye`, hint, `haan`: the RTO is written. The same holds for a booking, an address and the prepaid switch.
   - The hint says "If you want no more messages from us about this order, reply STOP", so `haan` can well mean "yes, no more messages".
   - F2.4 says "change nothing else", so the code does what the SPEC asks and the gap is in the SPEC. Suggested: after a hint, answer a bare yes by asking the pending question again, or let the hint repeat that question.

4. **should fix** - `app/understand.py:245-249`: two odd wordings still confirm (reproduced): `ok ha ha` and `all ok is it`. Both wrote to the TMS after all four questions. Only a message that starts with a laugh or with "is" is caught. This is finding 5 of round 2, which was a note there; VERIFY point 2 makes it a should fix because it writes.

5. **note** - `app/understand.py:164-170`: the first day or slot in the phrase list wins, also when the customer refuses it (reproduced). `aaj nahi, kal shaam` and `today is not possible, tomorrow evening` propose today, and `not morning, tomorrow evening` proposes the morning. The LLM is not asked, because day and slot both look complete. The proposal still needs a yes. This is older than this piece, but such wordings are common.

6. **note** - `app/understand.py:43-53`, `app/understand.py:224-230`: messages that F1 makes certain although they ask for something else (reproduced): `I am at the bus stop, message me`, `please don't stop messaging, come tomorrow`, `why did you stop calling me? come tomorrow`, `do not message, call me`, `do not contact my wife, contact me`, `message mat bhulna`. In the first one the two words only touch because the comma is dropped. VERIFY point 3 makes these notes for the next piece.

7. **note** - `tests/`: two rules still survive when broken (tried): the length of the conversation id (B4, `app/agent.py:188`) and the `time_parts` condition for an LLM yes (E3.4, `app/agent.py:80`). This is finding 6 of round 2. `check.py` covers the id.

8. **note** - `app/agent.py:690-700`: open from rounds 1 and 2 (reproduced). When a STOP raises before the state is saved, `fail_safe` answers "Our support team will take this from here". The next `tick` silences the conversation and tells the TMS, so the STOP is not lost.

9. **note** - `app/replies.py:194-199`: the hint asks for "a day and a time" in every conversation, also when we wait for an address or when the delivery is already booked. The text is the one F2 prescribes.

10. **note** - `app/understand.py:116-119`: open from rounds 1 and 2 (reproduced for `24/7` and `house 28/12`, which are read as a day). A date such as `2026-12-28` is not read at all. The first kind leads to a proposal that needs a yes.

11. **note** - `app/pii.py:55-59`, `app/agent.py:466`: findings 7 and 8 of round 2 are unchanged. Opt-outs stored by an older version do not match the new hash, so start with a fresh database. The Idempotency-Key that the TMS gets still starts with the conversation id.

12. **note** - `app/agent.py:525-544`: finding 9 of round 2 is unchanged. `_carry_out_again` mixes a bare `return` with `return None` and `return error`.

13. **note** - the working tree also has changes in `ai/p4/run.log`, `ai/p5/` and `ai/p6/`. Git cannot tell who made them.

## The earlier findings

Round 1:

- 1 (the desk writes after a STOP): **resolved**. Refused for an `NDRS` item and for one without a phone.
- 2 (question without a mark): **resolved** for the listed messages. See finding 4 for the rest.
- 3 and 4 (invented and missed STOP): **replaced by section F**, which is built as written.
- 5 (a refused repeat leaves the customer stuck): **resolved**, by its passing test and by reading.
- 6 (small talk blocks the write): **resolved**. After `hello` or a `stop_maybe`, `tick` books. After `no`, `STOP` or a new proposal it does not.
- 7 (tests for D5 and E7): **resolved**, by reading the new tests.

Round 2:

- 1 to 3 (stop wordings): **replaced by section F**. `Too many messages, stop`, `Stop, no messages` and `I don't want your messages` are now `stop_maybe`; `yes stop`, `stop bhai` and `stop sir` are an `opt_out`.
- 4 to 12 were notes. The ones that are still open are in the findings above.

Round 3:

- 1 (build section F): **resolved**. The word lists match F1 and F2, the comma splitting and `NOT_A_STOP` are gone, and `stop_hint` exists in four languages.
- 2 (round 2 findings marked should fix that are not about stop wordings): there were none.
- 3 (a unit test for each rule of F): **resolved**. All five rules of F that I broke made a test fail.

## The points of VERIFY.md

1. Readable: yes. Section F made the stop rules simpler than in round 2: two closed lists and two short functions. `_intent` shows the order in one place, though not why each rule stands where it does.
2. Nothing written without a clear yes: holds except for findings 2, 3 and 4. I tried 30 messages after each of the four questions, in all four languages. Questions, laughter, `🙏`, `👍👎`, `yes but morning`, `haan par subah`, `सही है?`, `சரியா` and `ஆம் ஆனால் காலை` wrote nothing.
3. Requests to stop:
   - (a) holds: every phrase of F1 is an `opt_out`, alone and inside a longer message.
   - (b) holds: of 25 messages of my own, the only ones read as `opt_out` contain an F1 phrase (finding 6).
   - (c) holds: a `stop_maybe` opted out only when the LLM said `opt_out`. No LLM, `unclear`, `yes` and `no` all gave the hint and kept the pending action. Five hints in a row did not hand over to the desk, and a silent state got no reply.
4. Samples: 300 of 300, and the eval reports 100.0%.
5. LLM fill: holds. At most one call per message, the day and slot of the rules are kept, and another intent changes nothing. No call was made in an `ADDRESS_ISSUE` conversation or during an address draft.
6. Hand back, STOP and opener repairs: hold. After each of the four outcomes, hand back and three ticks sent nothing and kept the outcome. A crash inside a STOP was repaired by `tick`, also when the LLM had found the STOP. The tests show one opener after a crash. The one extra message is finding 8.
7. Dates: 12 am, 12 pm, 11:59, 16:59, 17:00, `31/12` and an address with `28/12` are read correctly. Sunday moves to Monday. See findings 5 and 10.
8. Logs: hold. About 1,600 captured lines had no conversation id, name, phone, address, pincode, key or message text, and reading the log calls in `app/` agrees.
9. Texts: the Hindi and Hinglish texts, including `stop_hint`, read as correct and polite. The Tamil texts follow the SPEC and look polite, but I cannot judge like a native speaker whether `மிக அருகிலுள்ள நாள்` sounds natural for a date, or whether the Tamil `stop_hint` does.
10. Files: outside `ai/`, only allowed files changed. The older checks fail on their line limits only.
11. Unit tests: real. 14 of 16 broken rules made at least one test fail. The two that survived are in finding 7.
