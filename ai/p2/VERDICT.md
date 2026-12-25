VERDICT: PASS

`python3 ai/p2/check.py` printed `CHECK: PASS`. The unit tests ran 110 tests, all OK, in 1.9 s. No finding is a must fix. Findings marked "reproduced" were run against `tests/fake_tms.py` on the loopback address, or through `understand`.

## Findings

1. **should fix** - `app/understand.py:16-22`, `app/understand.py:199`: some messages that are not a clear yes count as one and carry out the pending action (reproduced).
   - After "We will cancel this delivery and return the order", each of `do you confirm?`, `correct?` and `ha ha` wrote `RTO_CONFIRMED` to the TMS.
   - `do you confirm?` passes because `do` and `you` are polite words. `ha ha` passes because `ha` is a yes-word.
   - The code follows the letter of rule 2, but this weakens VERIFY point 3, and an RTO is hard to undo.
   - Fix: a message with a question mark is never a yes. Accept `you` only after `thank`. Do not accept a repeated `ha`.

2. **should fix** - `app/understand.py:31-38`, `app/understand.py:188-190`: some clear requests to stop messages are still not an opt-out, so the customer gets another message (reproduced).
   - `please stop 🙏` gets the `redirect` text, because the emoji counts as a word. Amendment 4 covers this message: its only words are stop and a filler.
   - `செய்தி அனுப்ப வேண்டாம்` ("do not send messages") is read as `rto`, so the agent asks to cancel the order. Our own Tamil texts use the word `செய்தி`.
   - Also `unclear`: `संदेश मत भेजो` (our Hindi texts say `संदेश`), `मैसेज मत भेजिए`, `மெசேஜ் அனுப்பாதீர்கள்`, `message mat bhejiye`, `do not text me`, `stop sending me this`, `stop contacting me`, `stop calling me`, `स्टॉप`.

3. **should fix** - `app/understand.py:71-79`, `app/replies.py:211`: the agent does not understand its own Hinglish weekday names (reproduced).
   - We write `Somvaar`, `Shanivaar` and so on, but only `somvar`, `shanivar` and so on are read.
   - After "Hum Shanivaar 26 Dec ko shaam ke time delivery karenge", the customer wrote `nahi, Somvaar shaam`. The agent dropped the Monday and asked to confirm Saturday 26 Dec again. A quick HAAN then books the wrong day.
   - The usual Tamil forms `ஞாயிற்றுக்கிழமை` (Sunday) and `வியாழக்கிழமை` (Thursday) are not read either, because the SPEC words are not substrings of them.
   - Numeric dates such as `28/12 evening` have the same effect: only the slot is kept.

4. **should fix** - `app/agent.py:443-449`, `app/agent.py:412-432`: `hand_back` reopens a conversation that was already finished (reproduced).
   - Booked, then taken over, then handed back: `tick` sent a reminder and later replaced the outcome `reattempt` with `no_reply`. The rescued delivery disappears from the metrics.
   - A conversation closed after abuse got a reminder after we had promised "no more messages from us".
   - The customer can also book again after the hand back. That is a new, confirmed decision, but the SPEC says the agent never changes a finished booking.
   - The SPEC says "`hand_back` (state `open`)", so this is a gap in the SPEC. Suggestion: return to `resolved` or `closed` when there was such an outcome, and never let `tick` replace an existing outcome.

5. **should fix** - `app/agent.py:377-384`: a crash in the middle of a STOP can lose it at the TMS (reproduced by raising in `_begin_write`).
   - The state is saved as `opted_out` before the row in `tms_writes` exists. After a restart, `tick` finds nothing to send, and a second STOP is ignored at line 152.
   - Our own silence holds, and the window is short. Record the write before the state changes, or let a STOP in state `opted_out` send the opt-out when no such write exists.

6. **should fix** - `app/understand.py:16-25`, `app/understand.py:97`: common answers to our YES or NO question are `unclear` (reproduced).
   - Yes: `yes 👍`, `ok 👍`, `👍`, `yes go ahead`, `haan bhai`. The first three in a row sent a customer who had agreed three times to the desk, with nothing booked.
   - No: `no thanks`, `ji nahi`, `sahi nahi hai`, `galat hai`. The action stays pending and the customer gets the `redirect` text.
   - Nothing wrong is written. Dropping emoji before the words are compared solves the first group.

7. **note** - `app/db.py:96-111`, `app/agent.py:222`: after a crash in the middle of a write, some paths still give two TMS bookings (reproduced). Amendment 1 allows them, because the pending action was replaced by a different choice, and each write had its own yes.
   - `tomorrow evening`, yes, crash, `cancel it`, `tomorrow evening`, yes: the same date and slot is booked twice, with two keys. Comparing with earlier `pending` rows in `tms_writes` would close this.
   - `today morning`, yes, crash, two hours later `today morning` again: the first booking stays on the timeline and a second one for the next day is added.
   - A crash and then `no`: the agent says "No problem", but the booking is already in the TMS.

8. **note** - `app/agent.py:398-402`: `tick` repeats an opt-out that the TMS refuses for good (a 4xx) forever (reproduced with 422). Each tick makes a call and adds a `TMS_WRITE_FAILED` event. During an outage, each unsent opt-out also holds up the reminders for all its retries. Retry only after retryable errors, or put a limit on it.

9. **note** - `app/agent.py:172-189`: some answers to the landmark question are read badly (reproduced). Every address is still shown and needs a yes.
   - `opposite Good Morning Bakery` is read as a re-attempt in the morning, and the collected address is lost.
   - `no landmark` gives the landmark `no landmark`.
   - `House 14, Lane 4`, meant as a correction, becomes the landmark.
   - `Shiv Mandir ke saamne` keeps its marker, because only the Devanagari form is listed. The amendment does not list it either.

10. **note** - `app/understand.py:47-55`, `app/understand.py:101`: other likely messages that are read wrongly. None writes anything without a yes.
    - `I do not want cash, send payment link`, `do not cancel, come tomorrow` and `cancel mat karo` are `rto`.
    - `where is my order 1234567` is `address`, with the order number as the pincode.
    - `ordered on 20 Dec, still not here` is a re-attempt on the 20th.
    - `निकल गया क्या` holds `कल` and is read as tomorrow. `गुजरात` holds `रात` and is read as evening. The SPEC asks for substring matching.
    - `yes tomorrow evening` after the question gets the same question again.
    - An insult together with "do not message me" closes the conversation without an opt-out, as the rule order requires.

11. **note** - `app/agent.py:427-430`: a customer who answers after the reminder and then goes silent is handed over with the outcome `no_reply` (reproduced). The SPEC only describes a customer who "still has not written". Handing over is sensible, but `no_reply` is not accurate for the metrics.

12. **note** - `app/agent.py:414-418`: `tick` skips a conversation whose last message is not from the agent. After a desk message and a hand back, or after an exception while handling a message, nobody follows up on the silence (the first case reproduced). The SPEC asks for this condition.

13. **note** - `app/pii.py:55-58`: `+919811111111` and `9811111111` give different hashes, so a STOP from one did not silence the other (reproduced). The SPEC defines the hash this way. Using the last 10 digits would be safer. The unsalted hash can also be reversed by trying all numbers.

14. **note** - `app/replies.py`: wording. No text is wrong enough to mislead about money, and none is rude.
    - `date_alternative` (lines 142, 144): "Sabse pehle" and `அடுத்து வரக்கூடிய நேரம்` mean the earliest or next time. For a Wednesday that moves back to Monday, "nearest" is meant.
    - Hindi `पास की पहचान` (lines 17, 125, 131) can be read as an identity document. `पास का लैंडमार्क` is clearer.
    - Tamil `பின்கோடை` and `பின்கோடுக்கு` (lines 138, 150, 156) are understood, but `பின்கோட்டை` and `பின்கோட்டுக்கு` are the regular forms.
    - An NDR without a customer name gives "Hi , this is Dellivery" (reproduced).

15. **note** - `app/db.py:170-213`: there is no `close()`, which causes the `ResourceWarning` lines in the test run, and a dropped PostgreSQL connection is not reopened. `amount INTEGER` (line 11) would round an amount with paise on PostgreSQL. The sample amounts I saw are whole numbers.

16. **note** - `app/agent.py:270`: a space is missing after the comma in `key,**replies`.

17. **note** - `ai/p2/VERDICT-round2.md`: this file is byte for byte the same as `VERDICT-round1.md`. `ai/p2/run.log` shows no verifier run in round 2, so it is a copy and not a second review.

## Earlier findings

Both earlier verdict files hold the same list. Its must fix and should fix findings:

- 1 (must fix, second booking after a crash): **resolved**. The key is stored in the pending action in the same update that raises the number (`app/agent.py:304-314`), and a yes reuses it without changing the payload. Checks and unit tests cover a crash followed by a new `Agent`. What remains is in finding 7.
- 2 (yes in state `resolved`): **resolved** by amendment 3 and `app/agent.py:163-169`.
- 3 (stop wordings): **resolved** for every wording it listed. Other wordings are in finding 2.
- 4 (failed opt-out is lost): **resolved**. `tick` sends it again with the same key, also after a restart. See findings 5 and 8 for the edges.
- 5 (API keys lost at a restart): **resolved** with the table `tenant_keys`. The docstring at `app/agent.py:41-45` states the trade-off.
- 6 (polite confirmations): **resolved** for the wordings it listed. See findings 1 and 6.
- 7 (`ஆன்லைனில்`): **resolved**. All 31 prepaid samples pass.
- 8 (opener for a refused order): **resolved** in all four languages.
- 9 (missing tests): **resolved**. Each of the six listed cases now has a test.

The wording points of its finding 19 are changed as well.

## The points of VERIFY.md

1. Readable code: yes. Short functions, full names and useful docstrings. The interplay of `pending_text` and `only_sent` (`app/db.py:96-111`) is the hardest part to explain.
2. No double booking: holds for one decision. A yes after a crash, a lost response, eight parallel yes messages and a restart each gave one booking. The key is stored before the call. Finding 7 lists the paths with a second decision.
3. Nothing written without a clear yes: holds, except for the odd messages in finding 1. The opt-out is the only write without a yes.
4. No promise of money: holds for every template in all four languages.
5. Language quality: polite, and the Tamil texts say what they should. Wording points are in finding 14. I judged this by reading, not with a native speaker.
6. Logs and event details: hold. They carry ids, kinds, states, template keys, intents and error codes. The pincode in the TMS client's path is blanked.
7. Phone number: only the hash is stored in the phone column. A phone number that a customer types is stored in the message text, and next to an address it can end up in line1.
8. Order of the rules: follows the SPEC, plus the "who" rule at `app/understand.py:215`, which the `Aaj match kaun jeeta?` example needs. Misreadings are in findings 1, 2, 3, 6, 9 and 10.
9. SQL on PostgreSQL: portable by reading. I did not run it against a PostgreSQL server.
10. Date rules at the edges: right, by reading `app/dates.py`. Saturday evening asking for tomorrow gives Monday, late night uses the IST date, and a Sunday 3 days ahead gives the Saturday before it.
11. Unit tests: real tests, they do not read `pack/`, and they cover the branches of `receive`. Hand back after a finished booking has no test.
12. Files: outside `ai/`, `git status` shows only the twelve deliverables. Inside `ai/`, tracked files changed as well (`ai/p1/run.log`, `ai/p2/SPEC.md`, `ai/run_piece.sh`), and git cannot tell me who changed them.
