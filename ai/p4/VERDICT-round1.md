VERDICT: FAIL

Verifier's own runs: `python3 ai/p4/check.py` prints `CHECK: PASS`. `python3 -m unittest discover -s tests -t .` runs 172 tests, OK. `ai/p2/check.py` and `ai/p3/check.py` also pass. `eval/run_eval.py` gives 300 of 300. There is no earlier verdict. I also ran probes in memory with a scripted classifier and the fake TMS. Nothing was tried against the real LLM API.

## Findings

1. **must fix** - `app/agent.py:198` (with `app/agent.py:24` and `app/agent.py:200`): addresses and most of a phone number can reach the LLM.
   The SPEC's design rule says the LLM "never sees an address, a phone number or a name", and "Address text never goes to the LLM". The guard stops only messages that the rules call `address`, messages during an address draft, and runs of 5 to 7 digits. Ordinary messages get past it. Each of these is `unclear`, is not blocked, and has this masked text:
   - `302 Shanti Niwas, MG Marg` -> sent unchanged
   - `B-12 Rose Villa, Andheri West` -> sent unchanged
   - `I live at 14 Gandhi Marg behind Ganesh temple` -> sent unchanged
   - `pin 560 038` -> sent unchanged
   - `call me on 987 654 3210` -> `call me on 987 654 [NUMBER]`
   - `my number is 9876 543 210` -> `my number is [NUMBER] 543 210`

   With the full agent, `14 Gandhi Marg behind the big temple, call 98-76-54-32-10` reached the classifier completely unmasked in the states `open` (with a re-attempt draft), `resolved`, `closed` and `human`.
   Cause: `_is_address` needs a digit and two known address words, and `pii.mask` only sees digits that stand together.
   Suggested fix, inside `app/agent.py`, which the SPEC allows to change: before the call, return `found` when the digits of the message, joined across spaces, dots, brackets and hyphens, make a run of 5 or more, or when the message has a digit and does not look like only a time or a date, or has an address word (add marg, gali, villa, niwas, behind, opposite and the Hindi and Tamil words). When in doubt, do not send. Add tests with the messages above.

2. **should fix** - `app/agent.py:211` and `app/agent.py:255`: an LLM `yes` executes the pending write even when the message, or the LLM's own answer, contradicts it. Both cases were reproduced with scripted LLM answers:
   - Pending `rto`, the customer writes `do not cancel`, the LLM answers `yes`: the TMS status becomes `RTO_CONFIRMED`. The rules had already flagged this message as a conflict, and an RTO cannot be taken back in the chat.
   - Pending Tuesday evening, the customer writes `fine but the one following, early hours`, the LLM answers `yes` with `day_offset` 2 and `morning`: Tuesday evening is booked and the day and slot are dropped silently.

   The SPEC allows `yes` as an LLM intent, so this is not a breach of its letter. It does weaken "the LLM proposes, code decides", because one wrong model answer is enough for a write. Suggested fix: do not accept `yes` from the LLM when `found["conflict"]` is true or when the answer also has a day or a slot. Treat such an answer as `unclear`, or as `reattempt` when it has a day or slot. Also say in the system prompt (`app/llm.py:37`) that a yes with a condition or a change is not `yes`.

3. **should fix** - `eval/run_eval.py:196`: with `--llm`, failed LLM calls are not visible in the report. The rules alone already score 300 of 300, and only 15 sample messages reach the LLM. With a wrong key every call fails, and the report would still say `LLM calls: 15`, cost 0 and `overall: 100.0%`, with only warnings on stderr. Print the number of failed calls (rows of `llm_calls` with the intent `failed`) on its own line before `overall`.

4. **note** - `app/agent.py:176`: the LLM is also asked in the states `closed`, `needs_human`, `human` and `resolved`. The SPEC's conditions do not forbid it, and the comment gives the reason: a STOP that the rules missed. The price is that every unclear message to a human colleague is sent out and paid for, and that one wrong `opt_out` silences a customer who is talking to the desk (`send_as_human` then refuses). The owner should decide this on purpose.

5. **note** - `app/agent.py:179`: an `opt_out` named by the LLM is written to the TMS at once, without a yes. `ai/p4/check.py` demands exactly this, and stopping is the safe side. It is still the one exception to "every write still needs the customer's yes", so be ready to explain it.

6. **note** - `app/llm.py:156`: `timeout` of `urlopen` limits each socket operation, not the whole call. A server that sends its answer in small pieces can hold a message, and the lock of its conversation, for longer than 8 seconds. The normal cases (no connection, no answer) are covered.

7. **note** - `app/agent.py:215`: a call that was answered but could not be used (bad JSON, or no text block because `max_tokens` ran out) is stored with 0 tokens although it was billed. The cost is then slightly too low. This follows from the SPEC, where `classify` returns `None` on any failure.

8. **note** - `app/llm.py:14`: the two prices belong to `claude-haiku-5-5`. When `LLM_MODEL` names another model, the cost numbers are wrong without a warning. A comment in `.env.example` would be enough.

9. **note** - `app/main.py:59`: `USD_INR` accepts `nan`, `inf`, 0 and negative numbers. `nan` would make the metrics answer invalid JSON.

10. **note** - `app/pii.py:29`: only the customer's own name, spelled as in the NDR, is masked. `my wife Priya will take it` goes out with the name. The SPEC asks for `names=[customer name]` only, so this is a limit of the design and not a mistake in the code.

11. **note** - `tests/test_llm.py`: the 23 new tests are real tests, and they only talk to the fake TMS on 127.0.0.1. Not covered: `http_post` (an HTTP error status, a body that is not JSON) and the wiring in `app/main.py` (with and without a key, `LLM_MODEL`, `USD_INR`).

12. **note** - `ai/run_piece.sh`, `ai/p3/run.log`, `ai/p5/SPEC.md`: these tracked files differ from the last commit, and `ai/p5` and `ai/p6` hold new files. The SPEC forbids the worker to touch `ai/`. The content looks like the work of the pipeline and its owner, but git cannot show who made the changes.

## The points of VERIFY.md

1. Readable code: good. Functions are short, names are plain, and the docstrings say why.
2. Nothing personal reaches the LLM: **not met**, see finding 1. The rest holds: there is one call site, the text is masked first, and the request holds only the masked text, the reason code, the state and the pending kind.
3. No write by the LLM alone: met by the letter of the SPEC. The date and pincode checks are unchanged. See findings 2 and 5.
4. Failures fall back to the rules: met, both in `classify` and again in the agent. See finding 6 for the timeout.
5. System prompt: clear, and I found no wrong example in the four languages. The customer text is sent as a JSON value and called data, and `parse_answer` checks intent, ranges and types. One gap, the yes with a condition, is in finding 2.
6. Logs and events: met. They hold only the status, the exception class, token counts and the intent.
7. Cost numbers: the formula, the sum and the INR per rescued shipment are right. See findings 7 and 8 for the limits.
8. Eval harness: the outcome rules match `ai/p2/check.py`, except that the banned-word check of `no_promise` and the script check of the replies are missing; the SPEC does not ask for them here. A crash counts as a miss, no sample is skipped, and the percentage is cut and not rounded up. See finding 3.
9. Changes in older files: only what the SPEC allows, each under 60 added lines. `app/web.py` changed in one line.
10. Unit tests: real, with no call outside 127.0.0.1. See finding 11.
