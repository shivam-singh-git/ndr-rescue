# SPEC P6: hardening after the two independent reviews

## Why this piece exists

The verifiers of the agent (`ai/p2/VERDICT.md`) and of the web API (`ai/p3/VERDICT.md`) passed both pieces, but each listed findings marked "should fix". Read both files first. This piece fixes those findings. It adds no feature.

The sample chats in `pack/` cover few wordings. A person who tries the live chat will type other things: "yes 👍", "do you confirm?", "Somvaar ko aana", "please stop 🙏". The agent must read those correctly, and it must stay exactly as right as it is now on the 300 samples.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Files

Changed, only as described below: `app/understand.py`, `app/agent.py`, `app/replies.py`, `app/db.py`, `app/pii.py`, `app/llm.py` (the prompt text only), `app/poller.py`, `app/web.py`, `app/main.py`, `.env.example`, and the test files of these modules.

Do not create new modules. Do not touch `app/static/`, `app/pages.py`, `app/tms_client.py`, `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15, the standard library and `flask` only. No `async`, no metaclasses, no clever one-liners. Names are full words. Every function at most 40 lines, every class and function with a docstring.
- Line limits: `agent.py` 640, `understand.py` 400, `replies.py` 340, `db.py` 260, `pii.py` 80, `poller.py` 70, `web.py` 320, `main.py` 120. The checks of the earlier pieces will report their older, lower limits; that is expected, and it is the only failure they may report.
- `python3 ai/p2/check.py` replays the 300 samples. It must stay at 300 of 300.
- Never log message text, names, addresses, pincodes, keys or the conversation id (see B6).
- You are done only when `python3 ai/p6/check.py` prints `CHECK: PASS`. If `ai/p6/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## A. Reading a message (`app/understand.py`)

`understand(text)` keeps its keys and its rule order, except where this section says otherwise.

### A1. Emoji and symbols

Before any word is compared, drop emoji and pictographs from the text (Unicode categories `So` and `Sk`, the variation selectors, the zero width joiner and the skin tone modifiers). Two exceptions, checked before the emoji are dropped:

- a message that holds nothing but one or more of 👍 👌 ✅ ✔ (and spaces) is `yes`;
- a message that holds nothing but one or more of 👎 ❌ ✖ is `no`.

So `yes 👍`, `ok 👍` and `👍` are `yes`, and `please stop 🙏` is `opt_out`.

### A2. Yes and no

A yes or a no is a short message that says nothing else. The rules, in this order:

1. A message with a question mark (`?` or `？`) is never `yes` and never `no`. "do you confirm?" and "correct?" are `unclear`.
2. A message whose only word is `ha`, two or more times (`ha ha`, `haha`, `hahaha`), is laughter: `unclear`. A single `ha` stays a yes, and so does `haan haan`.
3. `no`: the message has a no-word, and every other word is a no-word, a yes-word or a filler. A negation next to a yes-word is a no: `sahi nahi hai`, `not correct`, `सही नहीं है`.
4. `yes`: the message has a yes-word, and every other word is a yes-word or a filler.

Add these words (keep the ones that are there):

- yes-words: `yup`, `ya`, `bilkul`, `fine`, `done`, `haanji`, `ஆமா`, `ஓகே`, `ओके`, `बिल्कुल`
- no-words: `not`, `incorrect`, `नही`, `சரியில்லை`
- fillers (never a yes or a no on their own): the old polite words, and `go`, `ahead`, `it`, `is`, `its`, `it's`, `that`, `thats`, `that's`, `this`, `all`, `bhai`, `bhaiya`, `sir`, `madam`, `mam`
- `you` is a filler only directly after `thank`.

`thanks` and `thank you` alone stay a `yes`, as before (amendment 5 of P2).

Examples that must hold: `yes go ahead`, `haan bhai`, `ok sir`, `yes that is correct`, `yes it is`, `bilkul sahi`, `हाँ जी बिल्कुल` are `yes`. `no thanks`, `ji nahi`, `nahi bhai`, `galat hai`, `not correct`, `that is wrong`, `गलत है` are `no`. `do you confirm` (no question mark) is not `yes`.

### A3. Asking us to stop

`opt_out` is now checked before `abusive`: a message with an insult and a request to stop messages is an `opt_out`.

A message is an `opt_out` when one of these holds (after A1):

1. Its only words are `stop` and stop fillers, or it is `स्टॉप` or `ஸ்டாப்` alone. Add the stop fillers `ok`, `okay`, `just`, `this`, `bas`, `karo`, `kar`, `do`, so `ok stop`, `stop karo` and `bas stop kar do` are an `opt_out`.
2. It has `stop` or `band` or `बंद`, and a messaging word.
3. It has a messaging noun and a negation that belongs to it:
   - Roman: a messaging noun with `mat` directly before or after it (`message mat bhejiye`, `mujhe mat message karo`), or one of the phrases `do not text`, `don't text`, `dont text`, `do not contact`, `don't contact`, `dont contact`, `do not message`, `don't message`, `dont message`, `do not msg`, `don't msg`, `dont msg`, `no more messages`, `no more message`, `no more msg`, `no more sms`, `unsubscribe`, `remove my number`
   - Hindi: one of `मैसेज`, `मेसेज`, `संदेश`, `एसएमएस` with `मत` directly after it, or together with `बंद` or `न भेजें` anywhere in the message
   - Tamil: one of `மெசேஜ்`, `செய்தி`, `எஸ்எம்எஸ்` together with one of `வேண்டாம்`, `அனுப்பாத`, `நிறுத்த` anywhere in the message

Messaging nouns: `message`, `messages`, `msg`, `msgs`, `sms`, `whatsapp`. Messaging words for rule 2: the nouns, and `messaging`, `texting`, `sending`, `contacting`, `calling`, `bhejna`, `bhejo`.

Must be `opt_out`: `please stop 🙏`, `stop sending me this`, `stop contacting me`, `stop calling me`, `do not text me`, `message mat bhejiye`, `mujhe message mat karo`, `संदेश मत भेजो`, `मैसेज मत भेजिए`, `स्टॉप`, `செய்தி அனுப்ப வேண்டாம்`, `மெசேஜ் அனுப்பாதீர்கள்`, `You are useless, stop messaging me`.

Must not be `opt_out`: `You people are useless idiots, stop wasting my time`, `तुम लोग बेकार हो, परेशान मत करो।`, `Pagal ho kya, baar baar message kyun` (these three stay `abusive`), `do not cancel, come tomorrow`, `message me the payment link` (`prepaid`), `cancel mat karo`.

### A4. Days, weekdays and dates

1. Hindi day words, slot words and weekday names (Devanagari) count only as whole words. `निकल गया क्या` holds no day, `गुजरात से हूँ` holds no slot.
2. Roman Hindi weekday names: a stem (`som`, `mangal`, `budh`, `guru`, `veer`, `shukra`, `shani`, `ravi`, `it`) directly followed by `var`, `vaar`, `war` or `waar`. So `Somvaar`, `shaniwar` and `itwaar` are understood.
3. Tamil weekday names also in their long form: add the stems `திங்கட்`, `வியாழக்`, `ஞாயிற்று`. So `வியாழக்கிழமை` and `ஞாயிற்றுக்கிழமை` are understood.
4. The agent must understand every weekday name it writes: for every language and every entry of `replies.WEEKDAY_NAMES`, `understand(name)["weekday"]` is that weekday.
5. A date in digits, `28/12`, `28-12`, `28.12`, with or without a year, gives `day_of_month` 28. The second number must be 1 to 12. This rule does not apply inside a message that is an address.
6. A clock time gives the slot when the message has no slot word. `am` and `pm` forms (`10 am`, `10:30am`, `6 pm`, `6 p.m.`) and 24 hour forms (`18:00`). Before 12:00 is `morning`, 12:00 to 16:59 is `afternoon`, 17:00 and later is `evening`. A number without `am`, `pm` or a colon is not a time. A message with a clock time and nothing else that the rules know is a `reattempt` with that slot and no day.

### A5. Pincodes

A number of exactly 6 digits is a pincode, as before. A number of 5 or 7 digits makes a message an address only when the message also has an address word or a pincode label (`pin`, `pincode`, `पिनकोड`, `பின்கோடு`). `where is my order 1234567` is `unclear`. The answer to our own pincode question is still read as before (`answer_part`).

## B. The agent (`app/agent.py`, `app/db.py`, `app/pii.py`, `app/llm.py`)

### B1. The LLM fills a missing day or slot

Until now the LLM is asked only for `unclear` and `conflict`. Add a third case: the rules say `reattempt`, a classifier exists, and after adding this message to the draft a day or a slot is still missing. Then ask the LLM with the masked text. When its intent is `reattempt`, take from its answer only what is still missing: the day fields (`day_offset`, `weekday`, `day_of_month`) when the rules found no day, the `slot` when the rules found no slot. Never replace what the rules found. When its intent is anything else, or the call fails, go on with what the rules found. The call is recorded like every LLM call. One message causes at most one LLM call.

Example: "come tomorrow after office hours" gives day 1 by the rules and no slot. The LLM answers `reattempt` with slot `evening`. The agent asks to confirm tomorrow evening.

In `app/llm.py`, add to the system prompt: how a clock time maps to a slot, in the words of A4.6 (with `12:00` and `17:00`), and that "after work", "after office" and "at night" mean `evening`.

### B2. Hand back

`hand_back` returns a conversation to the state that fits its outcome: `resolved` when the outcome is `reattempt`, `address_update`, `prepaid` or `rto`; `closed` when it is `closed_abuse`; otherwise `open`. A rescued delivery must stay rescued: after book, take over, hand back, `tick()` sends no reminder and the outcome is still `reattempt`.

### B3. A STOP must reach the TMS

1. In `_opt_out`, record the write (`_begin_write`) before `_record_opt_out` changes the state, so a crash in between leaves a row that `tick` finds. Keep these two method names; the check interrupts `_record_opt_out`.
2. When `tick` sends an unsent opt-out, it also makes sure the conversation is `opted_out` and the phone is on the opt-out list.
3. A STOP that arrives in state `opted_out` sends the opt-out to the TMS when this conversation has no opt-out write yet. It sends no message.
4. `tick` does not send an opt-out again after the TMS refused it with an error that is not retryable (a 4xx other than 429). It records that once on the timeline and leaves it.

### B4. A conversation without its first message

`start_with_ndr` for a conversation that exists, is `open` and has no message at all (a crash hit between storing it and the opener) sends the opener now. `created` stays `False`.

`_create` must not raise on an NDR with gaps: no `name`, `phone` null, `address` null, no `items`. A missing phone gives an empty `phone_hash`. An empty `phone_hash` never counts as opted out and is never put on the opt-out list. Keep the method name `_say`; the check interrupts it to act out the crash.

New conversation ids come from `secrets.token_hex(8)`, still with the leading `c`.

### B5. Phone numbers

`pii.hash_phone` hashes the last 10 digits, so `+91 98111 11111`, `09811111111` and `9811111111` give the same hash. A number with fewer than 10 digits is hashed as its digits.

### B6. The conversation id is the secret of the chat link

Add `pii.log_id(conversation_id)`: the first 8 hex digits of the SHA-256 of the id. Every log line that named a conversation id now carries `log_id` instead. Timeline events and API answers keep the real id.

## C. Words we send (`app/replies.py`)

1. An NDR without a customer name gets an opener and a reminder without a gap: no "Hi ,", no double space, no space before a comma, in all four languages.
2. Hindi: write `पास का लैंडमार्क` where the text says `पास की पहचान`.
3. Tamil: do not inflect the word `பின்கோடு`. Write `பின்கோடு எண்ணை` and `பின்கோடு எண்ணுக்கு`.
4. `date_alternative` must say that we offer the nearest day we can deliver, not the earliest one, in all four languages.
5. `agent.py` line with `key,**replies`: put the space after the comma.

## D. The web side (`app/poller.py`, `app/web.py`, `app/main.py`, `.env.example`)

1. Poller: one bad NDR must not block the others. Catch any exception per item, log its type and the `ndr_id`, count it in a new result key `skipped`, and go on. The cursor moves as if the item was handled. A `TmsError` from the page fetch still ends the poll as before.
2. `POST /api/console/test-ndr`: when the TMS refuses the demo key (401) answer `502 DEMO_KEY_REFUSED`, because a 401 on a console route means "log in first". When the TMS refuses the input (422) answer `400 BAD_REQUEST`.
3. `GET /health` answers like `GET /healthz`. Cloud Run keeps some paths that end in `z` for itself.
4. `create_app` reads a new setting `cookie_secure` (default `False`) and sets `SESSION_COOKIE_SECURE` from it, `SESSION_COOKIE_HTTPONLY=True` and `SESSION_COOKIE_SAMESITE="Lax"`.
5. `app/main.py`: strip white space from every environment value it reads, because a secret store often adds a line break. New variable `COOKIE_SECURE` (`1` turns it on), listed in `.env.example`.

## Tests

At least 30 new test methods across the test files of the changed modules. Each item above gets at least one test. The tests do not read `pack/`.
