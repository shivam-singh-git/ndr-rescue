VERDICT: PASS

Verifier's own runs (round 3): `python3 ai/p4/check.py` prints `CHECK: PASS`. `python3 -m unittest discover -s tests -t .` runs 179 tests, OK. `python3 eval/run_eval.py` gives 300 of 300, `LLM calls: 0`, `overall: 100.0%`.

I also ran the guard and the full agent in memory, with a scripted classifier and the fake TMS. Each "reproduced" below comes from that run. Nothing was tried against the real LLM API, and `http_post` was only read, not run.

No finding is a must fix. Findings 1 to 3 are worth fixing before real customers use this with a key.

## Findings

1. **should fix** - `app/agent.py:214` to `app/agent.py:218`: a customer who confirms in a full sentence can lose the pending action. Reproduced:
   - Pending `rto`, the customer writes `yes cancel it today`, the LLM answers `yes` with `day_offset` 0. The return is replaced by a re-attempt draft for today, and the customer is asked "What time suits you: morning, afternoon or evening?".
   - The same message with a plain LLM `yes`: the return is dropped and the reply is "No problem. Please tell us what you would like instead."
   - Pending `prepaid`, `yes, send the UPI link today`, LLM `yes` with `day_offset` 0: the payment is replaced by a re-attempt draft in the same way.

   The rules call these messages a conflict (cancel or UPI, plus a day word), and the fix of round 2 treats every conflict like "do not cancel". Without an LLM answer the rules simply repeat the right question, so here a correct LLM answer makes the result worse. Nothing wrong is written, and the customer can start again, so it is not a must fix.
   Fix: when the LLM says `yes` or `unclear` on a conflict and the rules' own intent equals the pending kind, return `found` so that the question is repeated, except when the message holds a phrase of `KEEP_ORDER_PHRASES`. Only that case should become `no`. Add the messages above as tests.

2. **should fix** - `app/agent.py:194` (with `app/agent.py:266`): a corrected address can reach the LLM after the customer rejects our address question, when the reason is not `ADDRESS_ISSUE`. Reproduced with `CUSTOMER_NOT_REACHABLE`: a full address is sent, we ask "Is that right?", the customer writes `no`, then `Rose Residency, Andheri West`. The `no` removed the draft, so the last message went to the classifier unchanged.
   By reading, `app/agent.py:424` has the same effect: a refused address write clears the draft and then asks for another pincode.
   All the conditions that the SPEC lists for the call are met here, and the text has no house number, so I do not rate it a must fix. It still goes against "Address text never goes to the LLM".
   Fix: do not ask the LLM in a chat that has already held an address draft, for example by checking the events for `UNDERSTOOD` with the detail `address`. Add the four-turn chat as a test.

3. **should fix** - `app/agent.py:284` (with `app/agent.py:263`): after an unclear message, a pending return stays confirmable. Reproduced: `Cancel it.`, then `please keep it` (LLM answers `unclear`), then `ok`. The TMS status becomes `RTO_CONFIRMED`, which the chat cannot take back. The last thing the customer read was "I can only help with this delivery...", which is not a yes/no question.
   This comes from piece P2: by reading, the rules alone do the same, and the LLM will normally answer `no` or `reattempt` here. The fix of round 2 covers only messages with the conflict flag.
   Fix: when an `rto` is pending and the message is unclear, repeat `confirm_rto` instead of sending `redirect`, and still count the message as unclear.

4. **note** - `app/llm.py:25` and `app/llm.py:34`: the word and number filter still has gaps in chats with other reasons. These pass unchanged: `do not cancel, come to 2nd A Main, Indiranagar`, `someone home by 14. Rose Residency`, `wrong, it is Prestige Heights`, `nine eight seven six five`. A filter of words cannot close this; the owner should be able to say so in the interview. A cheap gain is to add `main`, `phase`, `stage` and `avenue` to `ADDRESS_HINT`.

5. **note** - `app/pii.py:7`: a UPI id is not masked, because the e-mail pattern needs a dot after the `@`. `pay from ashak@okicici` is `unclear` and goes out unchanged. A UPI id often holds a name. Making the dot optional would hide it.

6. **note** - `app/pii.py:33`: name words shorter than three letters are not masked. For a customer named `Om Jha`, `Om here, who is this` goes out with `Om`. Other people's names (`my wife Priya will take it`) also go out. The SPEC asks for `names=[customer name]` only.

7. **note** - `app/pii.py:35` with `app/agent.py:198`: by reading, the name and the text are compared without Unicode normalisation. A Hindi name with a dot letter such as `फ़` can be stored in two forms, and then it is not masked. Normalising both to NFC would close this.

8. **note** - `app/agent.py:194`: the LLM is never asked in `ADDRESS_ISSUE` chats, and `may_hold_address_or_phone` blocks more messages than the SPEC lists. Both are stricter than the SPEC, serve its design rule and were asked for in earlier rounds. The SPEC has no amendment for them, so the owner should add one.

9. **note** - `app/agent.py:176`: an `opt_out` named by the LLM is written to the TMS without a yes, also in silent states. `ai/p4/check.py` demands this for an open chat, and stopping is the safe side. It is the one exception to "every write still needs the customer's yes".

10. **note** - `app/agent.py:263`: an LLM `yes` without a conflict, a day or a slot executes the pending write. The SPEC allows `yes` as an LLM intent. The comment at `app/agent.py:212` ("One wrong "yes" of the model must not be enough for a write") therefore promises more than the code does.

11. **note** - `app/agent.py:182`: by reading, an LLM `yes` in the state `resolved` makes the agent stay silent. If the model misreads a real question as `yes`, the customer gets no answer and no handoff.

12. **note** - `app/llm.py:184`: the timeout limits each socket operation, not the whole call. A server that answers slowly in pieces can hold a message for longer than 8 seconds. No connection and no answer are covered.

13. **note** - `app/agent.py:223`: an answer that was billed but could not be used is stored with 0 tokens, so the cost is slightly too low. This follows from the SPEC, where `classify` returns `None`.

14. **note** - `app/llm.py:15`: the two prices belong to `claude-haiku-5-5`. With another `LLM_MODEL` the cost is wrong without a warning.

15. **note** - `app/main.py:59`: `USD_INR` accepts `nan`, `inf`, 0 and negative numbers. `nan` would make the metrics answer invalid JSON.

16. **note** - `tests/test_llm.py`: `http_post` (an HTTP error status, a body that is not JSON) and the wiring in `app/main.py` (`LLM_MODEL`, `USD_INR`, no key) have no unit test of their own.

17. **note** - `ai/run_piece.sh`, `ai/p3/run.log`, `ai/p5/SPEC.md`: these tracked files differ from the last commit, and `ai/p5` and `ai/p6` hold new files. The worker may not touch `ai/`. It looks like the work of the pipeline and its owner, but git cannot show who made the changes.

## The findings of the earlier rounds

- Round 1, finding 1 (must fix, loose addresses and phone parts): **resolved**. Every message listed there is in `tests/test_llm.py:203`, in the open and in the human state, and none reaches the classifier. The remaining gaps are findings 2 and 4 above.
- Round 1, finding 2 (should fix, an LLM `yes` against a conflict or with a new day): **resolved**. Neither case writes any more. The side effect is finding 1 above.
- Round 1, finding 3 (should fix, failed calls not visible): **resolved**. `eval/run_eval.py:200` prints `LLM calls failed: <n>`.
- Round 2, finding 1 (must fix, answers to the address opener): **resolved**. `app/agent.py:194` returns before the call for `ADDRESS_ISSUE`, and `tests/test_llm.py:232` sends all six messages and expects no call.
- Round 2, finding 2 (should fix, `ok` after "do not cancel"): **resolved** for messages with the conflict flag. I replayed it with the LLM answers `yes` and `unclear`: the return is dropped, and a following `ok` writes nothing. See findings 1 and 3 above for what is left.
- Round 2, finding 3 (should fix, harmless times blocked): **resolved**. The five messages with numbers pass the guard in `tests/test_llm.py:218`, and `tests/test_llm.py:226` checks that numbers which may be a house or a phone still block. Words such as `near` and `ke paas` still block, which is the safe side.

## The points of VERIFY.md

1. Readable code: good. Short functions, plain names, docstrings that say why. The hardest parts to explain are the regular expression at `app/llm.py:25` and the rewriting of the intent at `app/agent.py:212`.
2. Nothing personal reaches the LLM: met for the paths the SPEC names. There is one call site, the text is masked first, and the request holds only the masked text, the reason code, the state and the pending kind. The remaining gaps are findings 2 and 4 to 7.
3. No write by the LLM alone: met by the letter of the SPEC. The date and pincode checks are unchanged. See findings 9 and 10.
4. Failures fall back to the rules: met, in `classify` and again in the agent. See finding 12 for the timeout.
5. System prompt: clear, with eleven examples, and I found no wrong one in the four languages. The customer text is a JSON value that the prompt calls data, and `parse_answer` checks the intent, the types and the ranges.
6. Logs and events: met. They hold the status, the exception class, the token counts and the intent.
7. Cost numbers: the formula, the sum and the INR per rescued shipment are right. See findings 13 to 15 for the limits.
8. Eval harness: I compared `judge` with `ai/p2/check.py`. The outcome rules are the same, except that the banned-word check of `no_promise` and the script check of the replies are missing, which the SPEC does not ask for. A crash counts as a miss, no sample is skipped, and the percentage is cut and not rounded up. The rules alone reach 100%, so this number says nothing about the quality of the LLM.
9. Changes in older files: only what the SPEC allows, apart from the stricter guard in finding 8. The largest growth is 49 lines net in `app/agent.py`; `app/web.py` changed in one line.
10. Unit tests: real, and with no call outside 127.0.0.1. `tests/test_llm.py` has 30 test methods. See finding 16.
