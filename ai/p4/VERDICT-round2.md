VERDICT: FAIL

Verifier's own runs (round 2): `python3 ai/p4/check.py` prints `CHECK: PASS`. `python3 -m unittest discover -s tests -t .` runs 176 tests, OK. `python3 eval/run_eval.py` gives 300 of 300, `LLM calls: 0`, exit line `overall: 100.0%`.

I also ran the guard (`understand`, `pii.mask`, `llm.may_hold_address_or_phone`) in memory over about 40 invented messages and all turns of the 300 samples. Two more probes were not permitted in this session: a multi-turn replay with a scripted classifier, and `http_post` against a local server. Findings that depend on them come from reading the code, and say so. Nothing was tried against the real LLM API.

## Findings

1. **must fix** - `app/agent.py:196` (with `app/llm.py:30`): the direct answer to our own address question can still go to the LLM.
   For the reason `ADDRESS_ISSUE` (70 of the 300 samples) the opener asks "Can you send the house or flat number, a landmark and the pincode?" (`app/replies.py:15`). At that moment nothing is pending, so neither the address-draft guard nor `_read_answer` applies. Only the word list is left. These messages are `unclear`, are not blocked, and would be sent unchanged (I ran the guard on each):
   - `Rose Residency, Andheri West`
   - `Rose Residency wing B, Andheri East`
   - `Prestige Heights, Whitefield, Bengaluru`
   - `Shiv Mandir ke bagal mein, Andheri`
   - `शिव मंदिर के बगल में, अंधेरी`
   - `it is the tall white building beyond the hospital`

   The SPEC says the LLM "never sees an address" and "Address text never goes to the LLM". A word list cannot close this, and I do not ask for a longer one.
   Fix: in `_second_opinion`, return `found` when `row["reason_code"] == "ADDRESS_ISSUE"`. The rules then decide alone in those chats. Add a test that starts a conversation with this reason, sends the messages above and expects no call. No check in `ai/p4/check.py` uses the LLM with this reason, and no sample turn with this reason reaches the LLM today, so nothing measured is lost.
   This finding is resolved when that is done. What remains for the other reasons is finding 4.

2. **should fix** - `app/agent.py:212` (with `app/agent.py:278` and `app/agent.py:257`): after "do not cancel", a later "ok" or "thanks" can still confirm the return.
   Found by reading. Pending is `rto`, the customer writes `do not cancel`, and the LLM answers `yes` (now turned into `unclear`) or `unclear`. `_redirect` sends "I can only help with this delivery...", which is not a yes/no question, but the state stays `awaiting_confirmation` and the pending `rto` stays. `tests/test_llm.py:228` even asserts that state. The next `ok`, `thanks` or `yes` is a rule `yes`, and `_execute` confirms the RTO, which the chat cannot take back.
   It needs a weak LLM answer first, so it is not a must fix. With no LLM the rules repeat the clear question `confirm_rto`, which is safer.
   Fix: when the opinion on a conflict message is `yes` without a day, or `unclear`, and an action is pending, treat it as `no` (the pending action is dropped and `ask_again` is sent), or return `found` so that the question is asked again. Extend the test with a following `ok` and check that no RTO is written.

3. **should fix** - `app/llm.py:91`: the new guard blocks many harmless messages, among them those the LLM was added for.
   Any digit outside a strict time or date form blocks the call. All of these are blocked:
   - `do not cancel, deliver tomorrow between 4 and 6`
   - `do not cancel, come after 6`
   - `don't cancel, I am back in 2 days`
   - `someone will be home after 5`
   - `between 4 and 6 pm please`

   For the first three the rules say `rto`, so a customer who wants the parcel is asked to confirm its return. The SPEC names "do not cancel, come tomorrow" as the reason for this piece. The words `near`, `block`, `floor` and `ke paas` block in the same way (`ghar ke paas hi hoon, aa jao`).
   Fix: also accept small number forms that only tell time, for example `after|before|by|around|between N (and|to|- N)` and `N days|hours|ghante|din`, with N of one or two digits. Add these messages to the test. Keep "when in doubt, do not send" for the rest.

4. **note** - `app/llm.py:30`: for the other reasons, place names without a digit or a listed word still pass, and so does a phone number in words (`nine eight seven six ...`). In the states `needs_human` and `human` an address draft was already dropped by `only_sent`, so an address written to the desk is protected by the word list only. Not asking the LLM in `human` would shrink this, at the price of missing a reworded STOP there. This is a limit of filtering by words; the owner should be able to name it in the interview.

5. **note** - `app/llm.py:26`: the time pattern takes any one or two digits before `am` or `pm`, so `Shop no 5 am complex` passes. Limiting the hour to 1 to 12 and the minutes to 00 to 59 is a cheap improvement, although it does not catch this example.

6. **note** - `app/pii.py:40`: only the customer's own name, spelled as in the NDR, is masked. `my wife Priya will take it` goes out with the name. The SPEC asks for `names=[customer name]` only.

7. **note** - `app/agent.py:176`: an `opt_out` named by the LLM is written to the TMS without a yes, also in silent states. `ai/p4/check.py` demands it for an open chat, and stopping is the safe side. It is the one exception to "every write still needs the customer's yes".

8. **note** - `app/agent.py:211`: an LLM `yes` without a conflict and without a day or slot still executes the pending write. The SPEC allows `yes` as an LLM intent, so this is by design, but one wrong answer to an `unclear` message is then enough for a write.

9. **note** - `app/llm.py:180`: the `urlopen` timeout limits each socket operation, not the whole call. By reading, a server that sends its answer slowly in pieces can hold a message for longer than 8 seconds. No connection and no answer are covered.

10. **note** - `app/agent.py:217`: an answer that was billed but could not be used is stored with 0 tokens, so the cost is slightly too low. This follows from the SPEC, where `classify` returns `None`.

11. **note** - `app/llm.py:15`: the two prices belong to `claude-haiku-5-5`. With another `LLM_MODEL` the cost is wrong without a warning.

12. **note** - `app/main.py:59`: `USD_INR` accepts `nan`, `inf`, 0 and negative numbers. `nan` would make the metrics answer invalid JSON.

13. **note** - `tests/test_llm.py`: `http_post` (an HTTP error status, a body that is not JSON) and the wiring in `app/main.py` (`LLM_MODEL`, `USD_INR`, no key) have no unit test.

14. **note** - `app/replies.py:241`: not part of this piece. The code knows the reason `FUTURE_DELIVERY`, but the pack (47 samples) and `fixtures/tms_probe.jsonl` use `FUTURE_DELIVERY_REQUESTED`. Those customers get the general opener and never the one written for them. The outcome accuracy does not show it.

15. **note** - `ai/run_piece.sh`, `ai/p3/run.log`, `ai/p5/SPEC.md`: these tracked files differ from the last commit, and `ai/p5` and `ai/p6` hold new files. The worker may not touch `ai/`. It looks like the work of the pipeline and its owner, but git cannot show who made the changes.

## The findings of round 1

- Round 1, finding 1 (must fix): **partly resolved**. Every message listed there is now blocked, in the open and in the human state, and `tests/test_llm.py:201` covers them. The case in finding 1 above is still open.
- Round 1, finding 2 (should fix): **resolved for the two reported cases**. A `yes` on a conflict no longer writes, and a `yes` with a day or slot becomes a new proposal. The prompt now says that a yes with a condition is not a yes. The follow-up message is finding 2 above.
- Round 1, finding 3 (should fix): **resolved**. `eval/run_eval.py:200` prints `LLM calls failed: <n>` before `overall`.

## The points of VERIFY.md

1. Readable code: good. Short functions, plain names, docstrings that say why. The two regular expressions at `app/llm.py:25` and `app/llm.py:30` are the hardest part to explain.
2. Nothing personal reaches the LLM: **not met**, see finding 1. The rest holds: one call site, masking before the call, and only the masked text, the reason code, the state and the pending kind in the request.
3. No write by the LLM alone: met by the letter of the SPEC. The date and pincode checks are unchanged. See findings 2, 7 and 8.
4. Failures fall back to the rules: met, in `classify` and again in the agent. See finding 9 for the timeout.
5. System prompt: clear, and I found no wrong example in the four languages. The customer text is a JSON value that the prompt calls data, and `parse_answer` checks the intent, the types and the ranges.
6. Logs and events: met. They hold the status, the exception class, token counts and the intent.
7. Cost numbers: the formula, the sum and the INR per rescued shipment are right. See findings 10 to 12 for the limits.
8. Eval harness: I compared `judge` with `ai/p2/check.py`. The outcome rules are the same, except that the banned-word check of `no_promise` and the script check of the replies are missing, which the SPEC does not ask for. A crash counts as a miss, no sample is skipped, and the percentage is cut and not rounded up. Only 15 sample turns, all with the gold action `redirect`, would reach the LLM, so the 100% says nothing about the quality of the LLM.
9. Changes in older files: only what the SPEC allows. The largest growth is 47 added lines in `app/agent.py`; `app/web.py` changed in one line.
10. Unit tests: real, and with no call outside 127.0.0.1. `tests/test_llm.py` has 27 test methods. See finding 13.
