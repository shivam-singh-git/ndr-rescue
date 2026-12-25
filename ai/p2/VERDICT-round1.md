VERDICT: FAIL

`python3 ai/p2/check.py` printed `CHECK: PASS`. The unit tests ran 84 tests, all OK, in 1.4 s. There are no earlier verdicts for P2. One finding must be fixed: a second booking is possible after a crash. Findings marked "reproduced" were run against `tests/fake_tms.py` on the loopback address.

## Findings

1. **must fix** - `app/agent.py:283-289`, `app/agent.py:311-332`: a restart in the middle of a write books twice (reproduced).
   - `_execute` always takes a new decision number. It never looks for an existing `pending` row in `tms_writes`, and the conversation stays `awaiting_confirmation` with its pending action until the call has finished.
   - Test: the process died after the TMS accepted the booking and before the result was saved. A new `Agent` on the same database then received "yes" again. The TMS timeline held 2 `REATTEMPT_SCHEDULED` events, with key `:1` left `pending` and key `:2` `done`.
   - Any exception other than `TmsError` between the insert and the saved result leaves the same state, so it has the same effect.
   - This breaks "One customer decision gets one `Idempotency-Key`, reused on every retry" and VERIFY point 2.
   - Fix: tie the key to the decision. For example, store the key inside the pending action in the same update that raises the decision number, and reuse it when a yes finds it there. Drop it when the pending action changes. The date re-check at lines 314-319 must not change the payload of a key that was already sent. Add a test for the crash.

2. **should fix** - `app/agent.py:165-168`: a "yes" in state `resolved` gets no reply and the state does not change (reproduced). The SPEC says: reply `handoff` once and move to `needs_human`, with no exception for a yes. The silence is sensible and books nothing, but it is an undeclared deviation, and `tests/test_agent.py:183` fixes it in place. Follow the SPEC or have the SPEC amended.

3. **should fix** - `app/understand.py:26-29`, `app/understand.py:130-134`: clear requests to stop messages are read as `unclear`, so the customer gets another message (the first two reproduced through `understand`, "Please stop" also through the agent).
   - `message mat karo`, `मैसेज मत करो`, `sms band karo`, `dont msg me`, `no more messages`: these are requests in the sense of rule 4, but the phrase list only holds a few fixed wordings.
   - `Please stop`, `Stop please`: rule 1 of the SPEC only covers the bare word, so this part needs a SPEC amendment.

4. **should fix** - `app/agent.py:357-371`: an opt-out that fails at the TMS is lost there. The row becomes `failed`, the state is `opted_out`, and nothing retries it or puts it in front of the desk. Our own silence holds, but the TMS never learns of the STOP. Reproduced with a restarted agent: the customer was told "You will get no more messages", while the TMS still had `opted_out` false.

5. **should fix** - `app/agent.py:53-54`, `app/agent.py:99-104`: API keys live only in memory. After a restart, every confirmed action, pincode check and STOP of a tenant fails until someone calls `start` for that tenant. A confirmed booking then goes to `needs_human` with `write_failed`. This is honest and safe, but P3 targets Cloud Run, where restarts are normal. Reload the keys at start-up, or decide on another source for them.

6. **should fix** - `app/understand.py:15-18`: common confirmations are not a yes. `Yes please`, `Haan kar do` and `Yes, thank you` give `unclear`, so a customer who just confirmed gets the `redirect` text (`Yes please` reproduced through the agent). Rule 2 needs every word to be a yes-word, so add polite filler words such as please, thank you, kar do, कर दो.

7. **should fix** - `app/understand.py:43-46`: `ஆன்லைன்` does not match the inflected form `ஆன்லைனில்`, because the final vowel sign differs. `பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?` is `unclear`. This explains all 3 prepaid misses of the replay. Our own Tamil opener (`app/replies.py:34`) uses `ஆன்லைனில்`, so customers will copy it. Match the stem `ஆன்லைன`.

8. **should fix** - `app/replies.py:25-28`: `open_customer_refused` asks "Do you still want it?" in all four languages, but a "yes" or "no" with nothing pending gets `redirect` (yes reproduced). A direct answer to our own question is treated as off-topic and counts towards the handoff. Ask a question whose answer the agent understands, such as "Shall we deliver again, on which day and slot, or cancel the order?"

9. **should fix** - `tests/test_agent.py`: the SPEC asks for every branch of `receive`. There is no test for:
   - a write refused with `OPTED_OUT` (`app/agent.py:340`)
   - an address write refused with a 422 (`app/agent.py:346`)
   - a TMS failure during the pincode check (`app/agent.py:268`)
   - a customer who opted out through another conversation (`app/agent.py:160`)
   - the `ask_pincode` question
   - two messages at once

10. **note** - `app/agent.py:361`: a STOP after a finished booking replaces the outcome `reattempt` with `opt_out` (reproduced). The P3 metrics count `rescued` by outcome, so that rescued delivery disappears from the numbers.

11. **note** - `app/agent.py:131`, `app/agent.py:206`: when the NDR has no `cod_amount`, the prepaid confirmation says "online payment of Rs None" (reproduced). I found no such NDR in the parts of the pack I searched.

12. **note** - `app/understand.py:121-127`, `app/replies.py:115-120`: a plain answer to our own address questions is often `unclear`: `near City Mall`, `SBI ATM`, `12 MG Road`, `B-17 Green Park`. The `ask_landmark` text works around it by asking for the pincode again. Three such answers send the customer to the desk. A better fix needs the agent to know which part it asked for, which the SPEC does not provide.

13. **note** - `app/understand.py:68`, `app/understand.py:165-173`: the clause rule of the SPEC loses address parts. The confirmation shows the result, so the customer can still say no.
    - `House 14, Dr. Ambedkar Road 2nd Cross, near SBI ATM, 400021` gives line1 `Ambedkar Road 2nd Cross`, without the house number.
    - `Flat 302, Shanti Apartments. Near SBI ATM. 560038` keeps only the pincode.
    - An address typed on four lines gives a line1 with line breaks in it and no landmark.

14. **note** - `app/understand.py:38-61`: other likely messages that are read wrongly. Every write still needs a yes.
    - `I do not want cash, send payment link`: `rto`
    - `do not cancel, come tomorrow`: `rto`
    - `अभी नहीं चाहिए, कल सुबह भेजो` and `இப்போது வேண்டாம், நாளை காலை வாருங்கள்` ("not now, come tomorrow morning"): `rto`
    - `not today, come tomorrow evening`: day offset 0
    - `Monday`: `unclear`, and `26 Dec morning`: the date is ignored. Our openers ask "Which day", so customers will write this.
    - `order 1234567 kal bhejo`: `address`, with the order number as the pincode
    - `Do not message me, idiots`: `abusive`, as the rule order requires, so the phone is not added to `opt_outs` and a later NDR would message this customer again.

15. **note** - `app/understand.py:104-118`: `ok` or an address in Roman letters switches a Hindi, Tamil or Hinglish conversation to English. The SPEC asks for this, but it will surprise customers.

16. **note** - `app/agent.py:142-148`: if handling a message raises an exception, the last stored message is from the customer. `tick` only looks at conversations whose last message is from the agent, so nobody follows up.

17. **note** - `app/pii.py:50-53`: the hash covers all digits, as the SPEC says. `+91 98...` and `98...` therefore give different hashes, and an opt-out is missed if the TMS changes the format. An unsalted hash of a 10-digit number can also be reversed by trying all numbers.

18. **note** - `app/db.py:129-159`: there is no `close()`, which causes the `ResourceWarning` lines in the test run. A dropped PostgreSQL connection is not reopened, so every call fails until a restart.

19. **note** - `app/replies.py`: some texts are understandable but not natural.
    - Tamil `date_alternative` (line 131): `அருகிலுள்ள நேரம்` suggests nearness in place. `அடுத்து வரக்கூடிய நேரம்` is clearer.
    - Tamil `open_future_delivery` (line 22): reads "because you asked later" and leaves out "for a later date".
    - Hindi and Hinglish `{slot} में` / `{slot} mein` (lines 44, 45, 68, 69, 129, 130) gives `सुबह में`. `सुबह` or `सुबह के समय` is natural.
    - Hinglish `open_future_delivery` (line 20): `baad mein mangwaya tha` can be read as "you ordered it later".

## The points of VERIFY.md

1. Readable code: yes. Names are full words, functions are short, and docstrings say what and why. `agent.py` sits exactly at its 440-line limit, so the fix for finding 1 needs room.
2. No double booking: **no**, see finding 1. The other paths hold: eight parallel "yes" messages gave one booking, a lost response gave one booking, and a yes after a failed write stays silent in `needs_human`. The key is stored before the call.
3. Nothing written without a yes: holds. The only write without one is the opt-out.
4. No promise of money: holds for every template in all four languages.
5. Language quality: polite throughout, no wrong or rude text found. See finding 19 for wording.
6. Logs and event details: hold. Details carry template keys, intents, reason codes, idempotency keys and error codes. The pincode in the TMS client's request path is blanked by the filter in `app/pii.py`.
7. Phone number: the agent stores only the hash. A phone number that a customer types into a message is stored as part of the message text.
8. Order of the rules: matches the SPEC, with one addition, the "who" rule at `app/understand.py:158`, needed for the `Aaj match kaun jeeta?` example. Misreadings are in findings 3, 6, 7, 12, 13 and 14.
9. SQL on PostgreSQL: by reading, it is portable. I did not run it against a PostgreSQL server.
10. Date rules at the edges: right. Saturday evening asking for tomorrow gives Monday, late night uses the IST date, and a Sunday 3 days ahead gives the Saturday before it.
11. Unit tests: real tests that do not read `pack/`. Coverage gaps are in finding 9.
12. Files: `git status` shows only the twelve deliverables outside `ai/`. The changes inside `ai/` are the SPEC, checks and run logs of the process, and I cannot tell from git who made them.
