VERDICT: FAIL

What was run:

- `python3 ai/p6/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: 223 tests, OK.
- `ai/p1/check.py` and `ai/p4/check.py`: PASS.
- `ai/p2/check.py` and `ai/p3/check.py`: fail on nothing but their old line limits (P3 also repeats the P2 result).
- `eval/run_eval.py --pack pack`: overall 100.0%, 300 of 300.
- My own probes against `tests/fake_tms.py`, and eleven runs of the unit tests in scratch copies outside the repo (one control, ten with a broken rule).

"Reproduced" below means that a probe showed it. The real TMS, a real LLM and PostgreSQL were not tried. There is no earlier verdict for P6.

## Findings

1. **must fix** - `app/agent.py:682-689` (`send_as_human`), with `app/agent.py:43-50` and `app/db.py:213-217`: the desk can write to a customer who said STOP, when the NDR has an empty `phone_hash` (reproduced).
   - After a STOP, `POST /api/console/conversations/<id>/messages` answers `409 OPTED_OUT` for an NDR with a normal phone. For an `NDRS...` NDR and for an NDR without a phone it answers `200 {"ok": true}` and stores the message. The state is `opted_out` in all three cases.
   - Cause: `send_as_human` looks only at the opt-out list, and since this piece an empty hash is never on that list.
   - This is a regression of this piece. It breaks E1.2 and E1.3 (a STOP counts for that conversation and silences it) and the method's own docstring. It hits every conversation made with the console's test-NDR button.
   - Fix: also refuse when `row["state"] == "opted_out"`. Add a test with an `NDRS` item and one without a phone.

2. **should fix** - `app/understand.py:24-27`, `app/understand.py:259-270`: a question typed without a question mark confirms the action (reproduced).
   - `is it done`, `is this correct`, `is it ok`, `is that right` and `is it confirmed` each wrote to the TMS after all four kinds of question, including `RTO_CONFIRMED`, which is hard to undo. `ha ha ok` does the same.
   - The code follows the letter of A2, but the new fillers `is`, `it`, `this` and `that` opened this gap, and VERIFY point 2 says that a question must not confirm.
   - Fix: a message that starts with `is` is neither a yes nor a no. `yes it is` and `that is correct` stay a yes.

3. **should fix** - `app/understand.py:228-233`, `app/understand.py:243-246`: a STOP is invented (reproduced). The customer is silenced for good, also for later NDRs with that phone, and the TMS is told.
   - `band` and `बंद` also mean "closed" or "switched off": `phone band tha, whatsapp karo`, `mera phone band tha, message kar dena`, `ghar band tha, message bhejo`, `shop band hai kal message karna`, `फोन बंद था, मैसेज करना`, `घर बंद था, कल मैसेज करें`. These are natural answers to "we could not reach you".
   - `stop` as a place: `I am at the bus stop, message me`, `near bus stop, whatsapp me the location`, `I was calling you, the bus stop is near`.
   - A negation that belongs to another word: `call mat, message karo`, `ஆர்டர் வேண்டாம், செய்தி அனுப்புங்கள்` ("I do not want the order, send a message").
   - The code follows the letter of A3.2 and A3.3, so the SPEC has the gap. Suggested: do not count `band` or `बंद` followed by `tha`, `hai`, `था` or `है`, nor `bus stop`, and do not match across a comma.

4. **should fix** - `app/understand.py:42-49`, `app/understand.py:220-246`: common requests to stop are missed (reproduced). The rules follow the lists of A3, but VERIFY point 3 says "never missed".
   - Read as `rto`, so we answer a request for silence by asking to return the order: `I don't want messages`, `I do not want any messages from you`, `message nahi chahiye`, `mujhe messages nahi chahiye`, `मुझे मैसेज नहीं चाहिए`. `conflict` is false for these, so the LLM is not asked either.
   - Read as `unclear`: `don't send messages`, `do not send me messages`, `do not send any more messages`, `dont send msgs`, `no messages please`, `no more texts`, `never message me again`, `opt out`, `leave me alone`, `mat bhejo message`, `messages na bheje`, `मैसेज न करें`, `band karo`, `बंद करो`, `நிறுத்துங்கள்`. An LLM may catch these, rules alone do not.

5. **should fix** - `app/agent.py:518-533`, `app/agent.py:597-610`: a confirmed write that `tick` repeats and the TMS then refuses leaves the customer stuck for good (reproduced).
   - Steps: `today evening`, yes, crash before the TMS call, the service is back two days later. `tick` sends the old date, gets a 422 and marks the write as failed.
   - The conversation stays in `awaiting_confirmation` with the customer's yes as the last message. Later ticks do nothing, because `_tick_one` (line 630) only follows up after an agent message. No reply, no reminder and no hand-over ever comes.
   - E4.1 asks that `retry_write` changes nothing on a failure. For `tick`, nobody is there to look, so the conversation should go to the desk after an error that is not retryable.

6. **should fix** - `app/agent.py:607-610`: `tick` does not finish an interrupted write when the customer wrote anything after the crash (reproduced).
   - `tomorrow evening`, yes, crash, `hello`: the redirect text becomes the last message, and the confirmed booking is never carried out by `tick`. E4.3 has no such condition.
   - The comment gives a good reason for a newer question, but a redirect asks nothing new. The reminder and later the desk still follow, so the booking is delayed and not silently lost. Carry it out unless the pending action was asked again, or have the SPEC amended.

7. **should fix** - `tests/`: two items have no unit test, although the SPEC asks for one per item.
   - D5: nothing in `tests/` imports `app/main.py`. Removing `.strip()` in `app/main.py:93` leaves the unit tests green (tried). Only `check.py` covers it.
   - E7: storing `None` for `attempted_at` in `_create` leaves the unit tests green (tried). The test in `tests/test_db.py` covers only the column.

8. **note** - `app/agent.py:670-680`: when the handling of a STOP raises before the state is saved, `fail_safe` sends "Our support team will take this from here" to a customer who just said STOP (reproduced). The next `tick` silences the conversation and tells the TMS, so the STOP is not lost. `fail_safe` could stay silent when an unsent opt-out write exists.

9. **note** - `app/understand.py:109-115`: numbers that are no date or time are read as one (reproduced): `24/7` is day 24, `5-10 minutes late` is day 5, `Rs 12.5 only` is day 12, `house 28/12` is day 28, `order 10:30` is a morning. The result is a proposal that needs a yes. A4.5 asks for this rule.

10. **note** - `app/understand.py:85-88`: `sat`, `sun` and `wed` as ordinary words are weekdays, so `I sat there` proposes a Saturday (reproduced). This is older than this piece.

11. **note** - `app/agent.py:79-86`: two paths differ from the letter of E3.4. An LLM `yes` that carries a day or slot of its own becomes a `reattempt`, and a conflict with something pending becomes `no`. Both existed before, and neither can write without a yes from the customer.

12. **note** - `app/web.py:38`: with `force=True` a cross-site form post with `text/plain` can carry a JSON body. The `SameSite=Lax` cookie still protects the console routes. E6.2 asks for this.

13. **note** - `app/web.py:301`, `.env.example`: `COOKIE_SECURE` is off by default, as specified. Set it to 1 in the deployment. Access logs of gunicorn or Cloud Run would also hold the conversation id, because it is part of the chat path. The code cannot prevent that.

14. **note** - the working tree also has changes in `ai/p4/run.log`, `ai/p5/` and `ai/p6/`. Git cannot tell who made them.

## The earlier findings that this piece had to fix

- `ai/p2/VERDICT.md` 1 (odd yes messages): the three listed messages are **resolved**. Finding 2 is a new variant.
- 2 (stop wordings): every listed wording is **resolved**. Others are in finding 4.
- 3 (weekday names, digit dates): **resolved**, in all four languages.
- 4 (hand back): **resolved** for all four outcomes and for abuse. I ran two ticks, two hours apart, after each outcome: no reminder and no changed outcome.
- 5 (crash in a STOP): **resolved**.
- 6 (common yes and no answers): **resolved**.
- `ai/p3/VERDICT.md` 1 (bad NDR blocks the poller), 2 (refused demo key) and 3 (refused input): **resolved**.

## The points of VERIFY.md

1. Readable: yes. Small functions with reasons in comments, and `_intent` shows the order of the rules in one place. It says that the order matters, but not why each rule stands where it does.
2. Nothing written without a clear yes: does not hold fully, see finding 2. I tried more than 40 messages after each of the four questions. Emoji, `👍👎`, `yes but morning`, `haan par subah`, `सही है?`, `சரியா` and `ஆம் ஆனால் காலை` wrote nothing. `thanks`, `ji`, `hai` and `all ok` confirm, as the SPEC defines.
3. STOP never missed and never invented: does not hold, see findings 3 and 4.
4. Samples: 300 of 300, and the eval reports 100.0%.
5. LLM fill: holds. At most one call per message, the day of the rules is kept, another intent or a failed call changes nothing, and messages with an address made no call.
6. Hand back, STOP and opener repairs: no second opener and no lost STOP found. A silenced conversation can get a new message through finding 1, and in the short window of finding 8.
7. Dates: 12 am is morning, 12 pm is afternoon, 31/12 and Sunday are read correctly, and a pincode or a full address gives no date. See finding 9 for the exceptions.
8. Logs: hold. About 1,800 captured lines had no conversation id, name, phone, address, pincode, key or message text, and reading every log call agrees.
9. Texts: the Hindi `पास का लैंडमार्क` and the new `date_alternative` read as correct and polite. The Tamil texts follow the SPEC and look polite, but I cannot judge like a native speaker whether `மிக அருகிலுள்ள நாள்` sounds natural for a date.
10. Files: outside `ai/`, only allowed files changed. The older checks fail on their line limits only.
11. Unit tests: mostly real. Six of ten broken rules made a test fail: the question mark, hand back, the shared `NDRS` phone, the LLM in `ADDRESS_ISSUE`, the LLM fill and the language on a yes. Four survived: the two in finding 7, the length of the conversation id, and the `time_parts` condition for an LLM yes (E3.4).
