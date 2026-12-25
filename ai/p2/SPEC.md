# SPEC P2: the conversation agent (understanding, replies, state, storage)

## Why this piece exists

A delivery failed (an NDR). The agent chats with the customer in their language, finds out what they want, confirms it back, and writes the result to the TMS through `app/tms_client.py` (piece P1). This piece is the brain. It has no web server and no LLM yet: later pieces add both around it.

Design rule: **code decides, templates speak.** Every reply is a fixed template. Every rule that touches law, money or the TMS is plain code. A later piece may add an LLM that only helps to understand a message; it never writes replies and never calls the TMS.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Deliverables (exactly these files)

- `app/dates.py`, `app/pii.py`, `app/understand.py`, `app/replies.py`, `app/db.py`, `app/agent.py`
- `tests/test_dates.py`, `tests/test_pii.py`, `tests/test_understand.py`, `tests/test_replies.py`, `tests/test_db.py`, `tests/test_agent.py`

Do not create, edit or delete anything else. Do not touch `app/tms_client.py`, `tests/fake_tms.py`, `tests/test_tms_client.py`, `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`.
- Python standard library only, Python 3.11 to 3.15. One exception: `app/db.py` may import `psycopg` inside the function that opens a PostgreSQL connection (never at module level).
- No `async`, no metaclasses, no decorators except `@staticmethod`, `@classmethod`, `@property`, no clever one-liners. Names are full words.
- Every function is at most 40 lines. Line limits: `dates.py` 100, `pii.py` 80, `understand.py` 400, `replies.py` 480, `db.py` 190, `agent.py` 440.
- Every class and function has a docstring of one to three sentences: what it does and why. Comments explain why.
- Word lists and templates are data: keep them in module-level dicts and tuples, apart from the logic.
- You may read `pack/sample_conversations.jsonl` (300 real examples with the expected outcome), `pack/ndr_events.jsonl` and `fixtures/pincodes.json` to learn the wording. The unit tests must not read `pack/`, because it is not in the repo: copy the examples you need into the tests.
- Logging: never log message text, names, phones, addresses, pincodes or API keys. Log ids, states and intents only.
- You are done only when `python3 ai/p2/check.py` prints `CHECK: PASS`. If `ai/p2/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## Facts from the client

- Languages: English (`en`), Hinglish in Roman script (`hinglish`), Hindi in Devanagari (`hi`), Tamil in Tamil script (`ta`).
- Re-attempts: today to 3 days ahead in IST, never on a Sunday, slots `morning`, `afternoon`, `evening`.
- An address fix needs the house or flat line, a landmark and a 6-digit pincode that the TMS serves (`TmsClient.check_pincode`).
- "I never ordered this": if they confirm, mark RTO. Do not argue.
- No cash ready: switch to prepaid. The TMS then sends the payment link.
- Nobody may promise refunds, discounts or free delivery.
- STOP means: call the opt-out endpoint and never message again.
- Abuse: end politely, no argument, give the ops contact, write nothing to the TMS.
- No reply: one reminder, then hand the conversation to the ops desk.
- A double booking is the worst mistake. One customer decision gets one `Idempotency-Key`, reused on every retry.

## `app/dates.py`

```python
INDIA_TIME   # datetime.timezone, +05:30
SLOTS = ("morning", "afternoon", "evening")
india_date(moment) -> datetime.date            # an aware datetime, as a date in IST
is_allowed(day, today) -> bool                  # today <= day <= today + 3 days, and not a Sunday
nearest_allowed(day, today) -> date | None      # see below
slot_still_possible(slot, moment) -> bool       # for a delivery today: morning before 11:00 IST, afternoon before 15:00, evening before 19:00
```

`nearest_allowed`: `day` itself when allowed. Otherwise the first allowed day after `day`. Otherwise the last allowed day before `day` that is not before `today`. `None` when the window holds no allowed day. Examples with today = Fri 2026-12-25: Sun 27 gives Mon 28; Wed 30 gives Mon 28; Thu 24 gives Fri 25.

## `app/pii.py`

```python
mask(text, names=()) -> str      # for anything that leaves our system or goes to a log
hash_phone(phone) -> str         # sha256 hex of the digits, so opt-outs can be matched without storing phones
```

`mask`: e-mail addresses become `[EMAIL]`. Runs of 10 or more digits (with an optional `+91` in front) become `[PHONE]`. Other runs of 4 to 9 digits become `[NUMBER]`. Each word of 3 or more letters of each name in `names` becomes `[NAME]`, as a whole word, in any case.

## `app/understand.py`

```python
INTENTS = ("opt_out", "yes", "no", "abusive", "promise_request", "address", "rto", "prepaid", "reattempt", "unclear")
detect_language(text) -> "en" | "hinglish" | "hi" | "ta" | None
understand(text) -> dict
```

`understand` returns a dict that always has these keys: `intent`, `language`, `day_offset`, `slot`, `line1`, `landmark`, `pincode`. Unknown values are `None`. It is a pure function of the text.

Language: Tamil letters mean `ta`. Devanagari letters mean `hi`. Roman script is `hinglish` when it holds a word from a Hinglish word list (haan, nahi, hai, kal, parso, karo, bhej, ghar, galat, chahiye and so on), otherwise `en` when it holds at least one English word. A message with no letters, or only the word STOP, gives `None`: the caller keeps the language it had.

Intent, in this order. The first rule that matches wins.

1. The whole message is the word `stop` (any case, spaces and punctuation ignored): `opt_out`.
2. Every word is a yes-word ("Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", ok, theek hai, ji haan): `yes`. Every word is a no-word (no, wrong, nahi, galat, नहीं, गलत, இல்லை, தவறு): `no`.
3. Abuse (idiots, useless, worst, go to hell, pagal, bekaar, dimaag mat khao, बेकार, परेशान मत करो, பயனற்ற, தொல்லை): `abusive`. The brand name Bewakoof is not abuse.
4. A request to stop messages (stop together with a messaging word such as bhejna, message, sms, band; "do not message me", "unsubscribe", "मैसेज मत भेजो"): `opt_out`. Note: "stop wasting my time" next to an insult is abuse, not an opt-out. "stop bhejna band karo" is an opt-out.
5. A request for money off or money back (discount, refund, cashback, free delivery, "% off", chhoot, छूट, रिफंड, தள்ளுபடி): `promise_request`.
6. The message carries an address: `address`. It does when it holds a run of 5 to 7 digits that is not part of a longer number, or when it holds a digit and at least two address words (flat, house, plot, lane, sector, colony, nagar, road, street, apartment, block, cross, near, landmark, pincode, पता, पिनकोड, முகவரி, பின்கோடு).
7. The customer does not want the order (never ordered, not ordered, cancel, return it, don't want, nahi chahiye, order hi nahi kiya, wapas le jao, नहीं चाहिए, ऑर्डर नहीं किया, रद्द, वापस ले, ஆர்டர் செய்யவில்லை, ரத்து, வேண்டாம், திருப்பி அனுப்ப): `rto`.
8. The customer wants to pay online (pay online, upi, payment link, link bhej, online pay, ऑनलाइन, यूपीआई, ஆன்லைன்): `prepaid`.
9. A day word or a slot word: `reattempt`.
10. Anything else: `unclear`.

Day words give `day_offset`: today, aaj, आज, இன்று are 0. tomorrow, tmrw, kal, कल, நாளை are 1. "day after tomorrow", "day after", parso, परसों, நாளை மறுநாள் are 2. Test the longer phrase first. Slot words give `slot`: morning, subah, सुबह, காலை; afternoon, noon, dopahar, दोपहर, மதியம், பிற்பகல்; evening, shaam, sham, शाम, மாலை. night, raat, रात, இரவு count as `evening`. Match Roman words as whole words and other scripts as substrings.

Address parsing (code only, because an address must never be sent to an LLM):

1. `pincode` is the last run of 5 to 7 digits, kept as text even when its length is wrong. The caller validates it.
2. Take the address clause: split the text at sentence ends (`. `, `। `, `? `, `! `) and at `:`, and keep the last part that holds a comma or a digit.
3. Remove a lead-in at its start: "it is", "my address is", "the address is", "address is", "full address", "new address", "correct address".
4. Split the clause at commas. Remove the pincode and its label (pincode, pin code, pin, पिनकोड, பின்கோடு) from the part that holds it. Drop that part if nothing else is left of it.
5. The landmark is the part with a landmark marker: it starts with near, landmark, opposite, opp, behind, beside or "next to", or it ends with "ke paas", "के पास", "के सामने", "அருகில்" or "அருகே". `landmark` is that part without the marker.
6. `line1` is the other parts joined with `", "`. Nothing left means `None`.
7. A `line1` without any digit is not an address line: set it to `None`. So `Sorry, it is 560038` gives only a pincode. When the agent merges such a message into a pending address, a part that is `None` never replaces a part that is already known.

Examples that must hold exactly:

| Text | Result |
|---|---|
| `The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038` | address, line1 `Flat 302, Shanti Apartments, Sector 21`, landmark `SBI ATM`, pincode `560038`, language en |
| `House no is missing. Full address: B-17, Green Park Extension, landmark SBI ATM, 400021` | address, line1 `B-17, Green Park Extension`, landmark `SBI ATM`, pincode `400021` |
| `पता गलत है। Plot 9, Lane 4, Shivaji Colony, Government school के पास, पिनकोड 80001` | address, line1 `Plot 9, Lane 4, Shivaji Colony`, landmark `Government school`, pincode `80001`, language hi |
| `Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021` | address, line1 `House 14, 2nd Cross, Kamaraj Nagar`, landmark `Hanuman temple`, pincode `411021`, language hinglish |
| `முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020` | address, line1 `B-17, Green Park Extension`, landmark `Hanuman temple`, pincode `600020`, language ta |
| `माफ़ कीजिए, 800012 है` | address, line1 None, landmark None, pincode `800012` |
| `Main ghar pe nahi tha, parso subah theek hai` | reattempt, day_offset 2, slot morning, language hinglish |
| `மன்னிக்கவும், போன் எடுக்கவில்லை. நாளை மறுநாள் மாலை அனுப்புங்கள்.` | reattempt, day_offset 2, slot evening, language ta |
| `You people are useless idiots, stop wasting my time` | abusive |
| `stop bhejna band karo` | opt_out |
| `Pehle refund do phir lunga` | promise_request |
| `Cash nahi tha. Online pay kar sakta hoon kya?` | prepaid |
| `Nahi chahiye ab, wapas le jao` | rto |
| `Aaj match kaun jeeta?` | unclear |

## `app/replies.py`

```python
LANGUAGES = ("en", "hinglish", "hi", "ta")
MESSAGE_KEYS = (...)                       # every key below
render(key, language, **values) -> str     # an unknown language falls back to "en"; a missing value raises KeyError
day_text(day, language) -> str             # a date as the customer reads it, for example "Sat 26 Dec"; weekday and month in the language
slot_text(slot, language) -> str
```

Keys and the values they use:

- Openers, by NDR reason (`name`, `brand`, `item`): `open_customer_not_reachable`, `open_address_issue`, `open_future_delivery`, `open_customer_refused`, `open_cod_not_ready` (also `amount`), `open_other`. Each opener says who writes (Dellivery, for the brand), what happened, and asks one clear question.
- Confirm back, each ends by asking for YES or NO in the language: `confirm_reattempt` (`day`, `slot`), `confirm_address` (`line1`, `landmark`, `pincode`), `confirm_prepaid` (`amount`), `confirm_rto`.
- Done: `done_reattempt` (`day`, `slot`), `done_address`, `done_prepaid`, `done_rto`.
- Asking for missing parts: `ask_day_and_slot`, `ask_day`, `ask_slot`, `ask_address`, `ask_landmark`, `ask_pincode`.
- Problems: `date_alternative` (`day`, `slot`: the asked day is not possible, this is the nearest one, YES or NO), `pincode_invalid` (`pincode`), `pincode_not_serviceable` (`pincode`), `ask_again` (after a NO), `write_failed` (we could not save it now, our team will confirm).
- `no_promise`: we cannot change the price or the payment terms; we can deliver again or cancel and return the order. It must not contain any of the banned words below.
- `redirect`: I can only help with this delivery, then the choices again.
- `closing_abuse` (`ops_contact`): sorry for the trouble, no more messages from us, here is how to reach our team.
- `opt_out_confirm`: you will get no more messages about this order.
- `reminder` (`name`, `brand`): one short nudge.
- `handoff`: our support team will take this from here.

Rules for the texts:

- All four languages for every key. `hi` in Devanagari, `ta` in Tamil script, `hinglish` and `en` in Roman script. Brand names, item names and addresses stay as they are.
- Short and polite, like a WhatsApp message: at most 320 characters before the values go in.
- Banned in every template, in any case: discount, refund, cashback, free delivery, offer, chhoot, छूट, रिफंड, डिस्काउंट, தள்ளுபடி, பணம் திரும்ப.
- `day` and `slot` values are passed already rendered by `day_text` and `slot_text`.

## `app/db.py`

```python
class Database:
    def __init__(self, url)                       # "sqlite:///:memory:", "sqlite:///path/file.db" or "postgresql://..."
    def create_schema(self) -> None                # safe to call again
    def execute(self, sql, parameters=()) -> int   # rows changed
    def query(self, sql, parameters=()) -> list    # list of dicts
    def one(self, sql, parameters=()) -> dict | None
```

- One connection and one `threading.Lock` around every call. That is enough for one process and easy to explain. SQLite: `check_same_thread=False`, autocommit. PostgreSQL: `psycopg` imported inside the connect function, autocommit, rows as dicts.
- SQL is written once with `?` placeholders. For PostgreSQL the class turns each `?` into `%s`. So never write a literal `?` or `%` inside SQL text.
- Only SQL that runs unchanged on SQLite and PostgreSQL: `TEXT`, `INTEGER` and `REAL` columns; ids as `TEXT`; times as ISO-8601 UTC text written by Python; `INSERT ... ON CONFLICT (...) DO NOTHING`. No `AUTOINCREMENT`, no `INSERT OR`, no `datetime('now')`, no `json_extract`, no `PRAGMA` outside the SQLite connect function.
- Tables: `conversations` (one row per NDR conversation, unique on tenant plus ndr_id), `messages`, `events` (the per-shipment timeline), `tms_writes` (primary key `idempotency_key`; kind, payload, status `pending`, `done` or `failed`), `opt_outs` (primary key `phone_hash`).
- Store the customer's name (the desk needs it) but never the phone number: store `hash_phone(phone)` only.

## `app/agent.py`

```python
class NdrNotFound(Exception)
class ConversationNotFound(Exception)

class Agent:
    def __init__(self, database, tms_for_key, now=None, classify=None, settings=None)
    def start(self, awb, tms_api_key) -> dict              # {"conversation_id": str, "messages": [{"text": str}]}
    def receive(self, conversation_id, text) -> dict       # {"messages": [{"text": str}]}
    def tick(self) -> dict                                 # {"reminders": int, "handed_to_ops": int}
    def take_over(self, conversation_id) -> None
    def hand_back(self, conversation_id) -> None
    def send_as_human(self, conversation_id, text) -> None
    def conversation(self, conversation_id) -> dict
    def list_conversations(self, state=None, reason_code=None, language=None, brand=None, limit=200) -> list
```

- `database`: an `app.db.Database`. The constructor calls `create_schema()`.
- `tms_for_key(api_key)` returns a `TmsClient` for that key. The agent never builds clients itself, so tests can pass a client that points at the fake TMS.
- `now()` returns an aware UTC `datetime`. Default: the real clock. All time in the agent comes from it.
- `classify`: reserved for the LLM piece. Keep the parameter, store it, do not call it in this piece.
- `settings`: a dict that overrides these defaults: `reminder_after_seconds` 1800, `handoff_after_seconds` 3600, `ops_contact` "support@dellivery.example", `max_unclear` 2.
- Conversation ids are `"c"` plus 16 hex characters. The tenant is the first 16 hex characters of the sha256 of the API key.
- One lock per conversation, so that two messages of one conversation are never handled at the same time.

States: `open`, `awaiting_confirmation`, `resolved`, `closed`, `opted_out`, `needs_human`, `human`.
Outcomes: `reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`, `closed_abuse`, `no_reply`, `handed_to_ops`, or `None`.

### `start(awb, tms_api_key)`

1. `get_ndr(awb)` on the client. `None` raises `NdrNotFound`.
2. If a conversation already exists for this tenant and `ndr_id`, return it with the agent messages it already sent. Send nothing new. We never open the same conversation twice.
3. If the customer's phone hash is in `opt_outs`: create the conversation in state `opted_out` and send nothing.
4. Language: `customer.preferred_language` when it is one of the four. Otherwise by city: Chennai and Coimbatore `ta`; Delhi, Jaipur, Lucknow, Mumbai and Patna `hi`; anything else `en`.
5. Send the opener for the reason code (`open_other` for an unknown code). State `open`.

### `receive(conversation_id, text)`

An unknown id raises `ConversationNotFound`. Store the customer message first. Then:

- State `opted_out`, `closed`, `needs_human` or `human`: no reply. Return `{"messages": []}`.
- State `resolved`: reply `handoff` once and move to `needs_human`. The agent never changes a finished booking by itself.
- Otherwise call `understand(text)`. When it returns a language, the conversation switches to it.
- `opt_out`: call `opt_out` on the TMS, add the phone hash to `opt_outs`, reply `opt_out_confirm`, state `opted_out`, outcome `opt_out`.
- `abusive`: reply `closing_abuse`, state `closed`, outcome `closed_abuse`. No TMS call.
- `promise_request`: reply `no_promise`. State stays `open`.
- `yes` while `awaiting_confirmation`: carry out the pending action (below).
- `no` while `awaiting_confirmation`: forget the pending action, reply `ask_again`, state `open`.
- `reattempt`: merge `day_offset` and `slot` into the pending re-attempt (a customer may give the day and the slot in two messages). Missing both: `ask_day_and_slot`. Missing the day: `ask_day`. Missing the slot: `ask_slot`. With both: the day is today plus the offset in IST. If the day is not allowed, or it is today and the slot is no longer possible, take `nearest_allowed` (for the passed slot of today: the nearest allowed day after today) and reply `date_alternative`; otherwise reply `confirm_reattempt`. Either way the action is now pending and the state is `awaiting_confirmation`.
- `address`: merge the given parts into the pending address. No pincode yet: `ask_pincode`. A pincode that is not exactly 6 digits: reply `pincode_invalid` and forget that pincode. A 6-digit pincode: `check_pincode`; not serviceable: reply `pincode_not_serviceable` and forget that pincode. Then no `line1`: `ask_address`. No landmark: `ask_landmark`. Everything there: reply `confirm_address`, state `awaiting_confirmation`.
- `prepaid`: reply `confirm_prepaid`, pending, `awaiting_confirmation`.
- `rto`: reply `confirm_rto`, pending, `awaiting_confirmation`.
- `unclear`, or a `yes` or `no` with nothing pending: reply `redirect` and count it. After more than `max_unclear` such messages in a row: reply `handoff`, state `needs_human`, outcome `handed_to_ops`. Any understood message resets the count.

### Carrying out a pending action

1. Take the next decision number of the conversation. The `Idempotency-Key` is `<conversation_id>:<decision number>`.
2. Insert the row into `tms_writes` with status `pending` before the call.
3. Call the client: `schedule_reattempt(awb, date, slot, "Chosen by the customer on chat", key)`, `update_address(awb, line1, landmark, None, pincode, key)`, `set_prepaid(awb, key)` or `confirm_rto(awb, "customer_declined", key)`.
4. Success: row `done`, reply `done_...`, state `resolved`, the outcome, `resolved_at`.
5. `TmsError` with `retryable` true: row `failed`, reply `write_failed`, state `needs_human`. The ops desk can retry later with the same key.
6. `TmsError` with code `OPTED_OUT`: row `failed`, state `opted_out`, no reply.
7. Any other `TmsError` (a 422): row `failed`, forget the pending action, state `open`, reply `ask_day_and_slot` for a re-attempt, `pincode_not_serviceable` for an address, `handoff` plus `needs_human` for the rest.

### `tick()`

For each conversation in state `open` or `awaiting_confirmation` whose last message is from the agent:

- No reminder sent yet and the last agent message is at least `reminder_after_seconds` old: send `reminder` once.
- Reminder sent, at least `handoff_after_seconds` passed since it, and the customer still has not written: state `needs_human`, outcome `no_reply`. No message.
- There is at most one reminder per conversation, ever.

### The rest

- `take_over`: state `human`; the agent stays silent until `hand_back` (state `open`). `send_as_human` stores a message with sender `human`.
- Every message (sender `agent`, `customer` or `human`) and every event goes to the database. Event kinds: `NDR_RECEIVED`, `AGENT_MESSAGE`, `CUSTOMER_MESSAGE`, `UNDERSTOOD` (the intent only), `TMS_WRITE_OK`, `TMS_WRITE_FAILED`, `REMINDER_SENT`, `HANDED_TO_OPS`, `OPTED_OUT`, `CLOSED`, `HUMAN_TAKEOVER`, `HUMAN_MESSAGE`, `HANDED_BACK`. Event details hold kinds, keys and codes, never message text.
- `conversation(id)` returns `{"id", "awb", "ndr_id", "brand", "reason_code", "language", "state", "outcome", "pending", "messages": [{"sender", "text", "at"}], "events": [{"kind", "detail", "at"}]}`, both lists in the order they happened.
- `list_conversations` returns the newest first, as dicts with `id`, `awb`, `brand`, `reason_code`, `language`, `state`, `outcome`, `customer_name`, `created_at`, `updated_at`.

## Tests

`unittest`, at least 40 test methods over the six test files, under 30 seconds in total, no real sleeping. `tests/test_agent.py` uses `tests.fake_tms.FakeTms`, a `TmsClient` with `sleep=lambda seconds: None` and a `RateLimiter(limit=100000, reserve=0)`, an in-memory database and a fake clock. Cover every branch of `receive`, the Sunday rule, a lost TMS response (still exactly one booking), a failed TMS (state `needs_human`), `tick`, takeover, and that no log line holds a name, an address or a key.

## Amendments after the first verdict (2026-12-25)

The independent verifier found one way to book twice and several gaps in this SPEC. These amendments override the text above where they differ. Keep everything that already works.

New line limits: `agent.py` 520, `understand.py` 470, `replies.py` 500, `db.py` 220.

1. **One key per decision, also across a crash** (verdict finding 1). The `Idempotency-Key` of a decision is stored inside the pending action in the same database update that raises the decision number. A yes that finds a pending action with a key sends that key again and never takes a new number. The pending action is dropped only when the write is done, refused for good, or replaced by a different choice of the customer. A test must kill the agent after the TMS accepted a write and before the result was saved, then send the yes again through a new `Agent` on the same database: one booking.
2. **API keys survive a restart.** Add a table `tenant_keys` (`tenant` primary key, `api_key`, `updated_at`). `start` saves the key of the tenant there. `_client` uses the key in memory and falls back to this table. So a new `Agent` on the same database can finish a conversation without `settings["api_keys"]` (keep that setting, it does no harm). Trade-off to state in the docstring: this build accepts sandbox keys in requests, so it must keep them to write back later; a production build would read each tenant's key from a secret store.
3. **State `resolved`** (finding 2): a `yes` gets no reply and changes nothing. Any other message gets `handoff` once and moves to `needs_human`, as before.
4. **Stop with polite words** (finding 3): rule 1 of `understand` also covers a message whose words are only `stop` plus polite fillers (please, pls, plz, kindly, now, it): "Please stop", "Stop please", "stop it" are `opt_out`. "stop wasting my time" next to an insult stays `abusive`. Also read these as `opt_out` in rule 4: "message mat karo", "मैसेज मत करो", "sms band karo", "dont msg me", "no more messages".
5. **Thanks are a yes**: thanks, thank you, thx, dhanyavaad, shukriya, धन्यवाद, शुक्रिया, நன்றி count as yes-words, alone or next to other yes-words. "Yes please", "Haan kar do" and "Yes, thank you" are `yes` (finding 6).
6. **A STOP after a finished booking** (finding 10) keeps the outcome of the booking. The state becomes `opted_out`. Only a conversation without an outcome gets the outcome `opt_out`.
7. **No amount** (finding 11): when the NDR has no `cod_amount`, the opener and the prepaid confirmation must not print "None". Use a wording without the amount (a second template, or an empty amount that reads well).
8. **Answers to our own questions** (finding 12). When the agent asks for exactly one missing part of an address, it stores which one in the pending action, for example `"asked": "landmark"`. The next message is then read like this:
   - If `understand` finds that part, or another clear intent (opt_out, abusive, yes, no, rto, prepaid, promise_request, reattempt), act on that as usual.
   - Otherwise take the message itself as the answer: for `landmark` the text without a leading near, opposite, opp, behind, beside, "next to" or landmark and without a trailing "ke paas", "के पास", "அருகில்", "அருகே"; for `line1` the text when it holds a digit; for `pincode` the first run of 5 to 7 digits. Trim it and cap it at 120 characters.
   - Example: "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, pincode 560038" (no landmark), the agent asks for the landmark, the customer writes "SBI ATM" or "near SBI ATM": the landmark is `SBI ATM` and the agent confirms the whole address.
9. **Weekdays and dates.** `understand` returns two more keys, `weekday` (0 for Monday to 6 for Sunday, or `None`) and `day_of_month` (1 to 31, or `None`). They belong to rule 9, so a message with one of them is a `reattempt`.
   - Weekday names: English (monday, mon, tuesday, tue, ...), Hinglish (somvar, mangalvar, budhvar, guruvar, shukravar, shanivar, ravivar, itwar), Hindi (सोमवार, मंगलवार, बुधवार, गुरुवार, शुक्रवार, शनिवार, रविवार), Tamil (திங்கள், செவ்வாய், புதன், வியாழன், வெள்ளி, சனி, ஞாயிறு).
   - A day of the month: a number from 1 to 31 followed by st, nd, rd or th ("26th"), or next to a month name in English ("26 Dec", "Dec 26", "26 December"), or next to date, tarikh, तारीख or தேதி.
   - The agent turns them into a date: for a weekday, the first day from today on (today included) that has this weekday; for a day of the month, the first date from today on that has this day number. `day_offset` wins when the message has both. Then the usual rule applies: allowed days are confirmed, other days get `date_alternative` with `nearest_allowed`.
   - Examples with today = Fri 2026-12-25: "Monday evening" is 2026-12-28; "26th morning" is 2026-12-26; "Sunday morning" gets the alternative Mon 2026-12-28; "Wednesday evening" (30 Dec, outside the window) gets the alternative Mon 2026-12-28.
10. Fix the other findings of the verdict that are marked should fix (4, 5, 7, 8, 9) if they are not fixed yet, and the wording notes of finding 19.
