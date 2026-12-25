# SPEC P7: fixes before the service goes live

## Why this piece exists

The service goes live on Cloud Run with a PostgreSQL database that is reached over the internet (Supabase, free plan). Three things must be right before real people use the link:

1. The app must survive a dropped database connection.
2. A yes must only confirm a question that is still open. The verifier of piece P6 passed that piece, but showed four ways in which a write can still happen that the customer did not clearly ask for (`ai/p6/VERDICT.md`, findings 1 to 4). Read them first.
3. The poller must be limited to the pilot brands, or it opens 2,000 chats that nobody answers.

Plus three small findings on the pages (`ai/p5/VERDICT.md`, findings 1 and 2 and note 13).

The owner of this repo must explain every line in an interview. Write plain, boring, readable code. Where a rule can be removed instead of patched, remove it.

## Files

Changed, only as described below: `app/db.py`, `app/understand.py`, `app/agent.py`, `app/replies.py`, `app/poller.py`, `app/web.py`, `app/main.py`, `app/pages.py`, `app/templates/conversation.html`, `app/templates/console_list.html`, `.env.example`, and the test files of these modules.

Do not create new modules. Do not touch `app/tms_client.py`, `app/llm.py`, `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15, the standard library and `flask` only (`psycopg` is imported lazily in `app/db.py`, as now). No `async`. Every function at most 40 lines, every class and function with a docstring.
- Line limits: `agent.py` 760, `understand.py` 440, `db.py` 300, `replies.py` 340, `poller.py` 80, `web.py` 350, `main.py` 125, `pages.py` 335. The checks of earlier pieces may report their older, lower limits; that is the only failure they may report.
- `python3 ai/p2/check.py` replays the 300 samples. It must stay at 300 of 300.
- You are done only when `python3 ai/p7/check.py` prints `CHECK: PASS`. If `ai/p7/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## A. The database connection (`app/db.py`)

1. Keep two functions at module level with exactly these names, because the check replaces them:
   - `_connect_postgresql(url)`: opens the connection. Add `connect_timeout=10` and TCP keepalives (`keepalives=1`, `keepalives_idle=30`, `keepalives_interval=10`, `keepalives_count=3`), so that a dead connection is noticed within a minute.
   - `_connection_errors()`: returns the tuple of exception types that mean "the connection is gone": `(psycopg.OperationalError, psycopg.InterfaceError)`. It imports `psycopg` inside, like `_connect_postgresql`.
2. `Database` remembers its URL. For PostgreSQL only, every statement runs like this, inside the lock:
   - If the connection says it is closed or broken (`closed` or `broken` is true), open a new one first.
   - Run the statement. If it raises one of `_connection_errors()`, open a new connection and run the statement once more. A second failure is raised to the caller.
   - Each time a connection is reopened, log one WARNING `database connection reopened`. Never log the URL.
3. SQLite is unchanged.
4. Say in the docstring what the retry can cost: when the connection died after the server had applied the statement, the statement runs twice. For this pilot a doubled timeline row is accepted; a doubled TMS write is impossible, because the TMS dedupes on the Idempotency-Key.

## B. A yes confirms only an open question

### B1. "Do not cancel" is never a return

When a message matches `KEEP_ORDER_PHRASES`, the rules never give `rto`. They give `reattempt` when `time_parts` finds a day or a slot, otherwise `unclear`. `conflict` stays true, so the LLM is still asked where that is allowed.

### B2. A thumbs down is a no-word

👎, ❌ and ✖ count as no-words wherever they stand. `ok 👎` and `yes ❌` are `no`.

### B3. The words that make a yes or a no

Section A2 of P6 added the fillers `is`, `it`, `its`, `it's`, `that`, `thats`, `that's`, `this` and `all`. They opened gaps ("is it done", "all ok is it"). Remove these nine from the fillers, and remove the special cases that later rounds added for a message that starts with "is" or with a laugh.

Add two closed lists of whole messages. After the emoji are dropped and the fillers that remain (`please`, `pls`, `plz`, `go`, `ahead`, `bhai`, `bhaiya`, `sir`, `madam`, `mam`, `kar`, `do`, `dijiye`, `कर`, `दो`, `दीजिए`, and `you` after `thank`) are set aside, the message must equal one of them:

- yes: `yes that is correct`, `yes that is right`, `yes that's correct`, `yes that's right`, `that is correct`, `that is right`, `that's correct`, `that's right`, `thats correct`, `thats right`, `yes it is`, `it is correct`, `it is right`, `this is correct`, `yes this is correct`, `all good`, `all ok`
- no: `that is wrong`, `that's wrong`, `thats wrong`, `this is wrong`, `it is wrong`, `that is not right`, `that is not correct`, `that's not right`, `that's not correct`

The word rules of P6 stay for everything else (a yes-word with only yes-words and fillers around it; a no-word with only no-words, yes-words and fillers around it).

A laugh is never a yes: a message that holds `haha`, `hehe`, `lol`, or the word `ha` more than once, is not a `yes`, whatever else it holds. `ok ha ha` is `unclear`.

### B4. Only an open question can be confirmed (`app/agent.py`)

1. The pending action gets a flag `confirm_open`. It is set to true when the agent sends a confirmation question for it (`confirm_reattempt`, `date_alternative`, `confirm_address`, `confirm_prepaid`, `confirm_prepaid_no_amount`, `confirm_rto`). It is set to false when the agent sends any other text in answer to a customer message (the hint, the redirect, the no-promise text and so on). The reminder of `tick` does not change it.
2. A `yes` in `awaiting_confirmation` carries the action out only when `confirm_open` is true. Otherwise the agent sends the confirmation question for the pending action again, which opens it, and writes nothing.
3. A message in `awaiting_confirmation` that ends as `unclear` (after the LLM, where it is asked) gets the confirmation question again instead of the redirect text. It still counts as an unclear message, so the third one in a row goes to the desk as before.
4. Put the sending of the confirmation question for a pending action into one method, `_ask_to_confirm(row, pending)`, and use it everywhere. Keep that name; the check does not call it, but the next reader will look for it.

Examples that must hold:
- `I never ordered this. Cancel it.`, then `message nahi chahiye` (the hint), then `haan`: nothing is written, the customer gets the cancel question again. A second `haan` then confirms.
- `I never ordered this. Cancel it.`, then `do you confirm?`: the customer gets the cancel question again, and `Yes, correct` then confirms.
- `cancel mat karo` in a fresh conversation, then `Yes, correct`: nothing is written.

## C. Pilot brands (`app/poller.py`, `app/web.py`, `app/main.py`)

1. `poll_new_ndrs(agent, client, tms_api_key, cursor, max_new=20, max_pages=3, brands=())`. With brands given, an item of another brand is skipped: no conversation, counted in the new result key `other_brand`, and it does not count towards `max_new`. With no brands, every item is taken, as now.
2. `create_app` reads the setting `pilot_brands` (a tuple, default empty) and passes it on. `app/main.py` reads `PILOT_BRANDS` (brand names separated by commas, spaces around a name ignored). List it in `.env.example`.
3. The comparison ignores case.

## D. Small findings on the pages and the opener

1. `app/pages.py`: strip `q` before it is used, so an AWB pasted with a space finds its conversation.
2. A conversation without a customer name shows its AWB where the name would stand: in the list row, and in the title and the heading of the conversation page.
3. `app/replies.py`: the TMS reason code is `FUTURE_DELIVERY_REQUESTED`. Such an NDR must get the opener `open_future_delivery`, not `open_other`. Keep `FUTURE_DELIVERY` working too.

## Tests

At least 20 new test methods across the test files of the changed modules, at least one per numbered item above. The database tests use a fake connection, as the check does; they need no PostgreSQL server.
