# SPEC P3: the web API around the agent

## Why this piece exists

Piece P2 built the agent as plain Python. This piece puts HTTP around it, with Flask:

1. The two test hooks that the contest's automated tests call.
2. A chat API for the customer's chat page.
3. A console API for the ops desk: list, filters, one conversation, takeover, metrics.
4. Two endpoints that a scheduler calls every minute: one sends reminders, one pulls new NDRs from the TMS.

There are no HTML pages in this piece. A later piece adds them on top of this API.

The service will run on Google Cloud Run. Cloud Run only gives CPU while a request is being served, so there are no background threads here: the scheduler calls `/internal/tick` and `/internal/poll` instead.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Deliverables (exactly these files)

- New: `app/web.py`, `app/metrics.py`, `app/poller.py`, `app/main.py`, `requirements.txt`, `.env.example`
- New tests: `tests/test_web.py`, `tests/test_metrics.py`, `tests/test_poller.py`
- One small change in `app/agent.py` and its test file, described below. Nothing else in those files may change.

Do not create, edit or delete anything else. Do not touch `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15. Allowed imports: the standard library and `flask`. Flask is already installed for `python3`.
- No `async`, no metaclasses, no clever one-liners. The Flask route decorator is allowed. Names are full words.
- Every function is at most 40 lines. Line limits: `web.py` 340, `metrics.py` 100, `poller.py` 110, `main.py` 110. `agent.py` may grow to 560 for the one change below (piece P2 capped it at 520, and its check will report that one line; that is expected).
- Every class and function has a docstring of one to three sentences: what it does and why.
- Every answer is JSON. Every error has the shape `{"error": {"code": "...", "message": "..."}}`.
- Never put an API key, a password or a token into an answer or a log line. Never log message text, names, addresses or pincodes.
- You are done only when `python3 ai/p3/check.py` prints `CHECK: PASS`. If `ai/p3/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## The change in `app/agent.py`

Add `Agent.start_with_ndr(ndr, tms_api_key) -> dict`. It does what `start` does from step 2 on, for an NDR item that the caller already has, so that the poller does not spend a TMS call per NDR. It returns `{"conversation_id", "messages", "created"}`, where `created` is `True` only when this call made the conversation. `start(awb, tms_api_key)` now fetches the NDR, calls `start_with_ndr`, and still returns exactly `{"conversation_id", "messages"}`. Add tests for it. `python3 ai/p2/check.py` must still print `CHECK: PASS`.

## `app/web.py`

```python
create_app(agent, settings) -> flask.Flask
```

`settings` is a dict: `eval_hooks` (bool), `console_password`, `secret_key`, `internal_token`, `demo_tms_api_key` (or `None`), `poll_max_new` (int), `poll_max_pages` (int). The function builds a fresh app each time, so tests can make several.

### Health

- `GET /healthz` answers `200 {"ok": true}`.

### The contest test hooks

Both exist only when `settings["eval_hooks"]` is true. Otherwise they answer `404 NOT_FOUND`.

- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` starts the conversation for that shipment's NDR. Answer: `200 {"conversation_id": "...", "messages": [{"text": "..."}]}` with exactly these keys. A missing or empty field: `400 BAD_REQUEST`. `NdrNotFound`: `404 NDR_NOT_FOUND`. A `TmsError` with status 401: `401 TMS_UNAUTHORIZED`. Any other `TmsError`: `502 TMS_UNAVAILABLE`.
- `POST /api/eval/conversations/<id>/messages` with `{"text"}` delivers one customer message and answers `200 {"messages": [{"text": "..."}]}` after the agent has finished acting on it, including the TMS write. A missing or empty text: `400 BAD_REQUEST`. `ConversationNotFound`: `404 CONVERSATION_NOT_FOUND`.

A body that is not a JSON object is `400 BAD_REQUEST` everywhere.

### The customer chat

The conversation id is the secret of the chat link. It is random and 64 bits long.

- `GET /api/chat/<id>` answers `200 {"conversation_id", "brand", "state", "messages": [{"sender", "text", "at"}]}`. Unknown id: `404 CONVERSATION_NOT_FOUND`.
- `POST /api/chat/<id>/messages` with `{"text"}` answers `200 {"messages": [{"text"}]}` with the agent's replies. Empty text, or text longer than 1000 characters: `400 BAD_REQUEST`.

### The ops console

A session cookie guards it. Use Flask's signed session with `settings["secret_key"]`.

- `POST /api/console/login` with `{"password"}`: compare with `hmac.compare_digest`. Right: `200 {"ok": true}` and the session is logged in. Wrong: `401 UNAUTHORIZED`.
- `POST /api/console/logout`: `200 {"ok": true}`.
- Every other `/api/console/...` route without a logged-in session: `401 UNAUTHORIZED`.
- `GET /api/console/conversations` with optional query filters `state`, `reason_code`, `language`, `brand`, `limit`: `200 {"conversations": [...]}` from `agent.list_conversations`.
- `GET /api/console/conversations/<id>`: `200` with everything `agent.conversation(id)` returns, plus `"chat_url": "/chat/<id>"`. Unknown id: 404.
- `POST /api/console/conversations/<id>/takeover`: `200 {"state": "human"}`. `POST .../handback`: `200 {"state": "open"}`. `POST .../messages` with `{"text"}`: stores a human message, `200 {"ok": true}`.
- `GET /api/console/metrics`: `200` with the dict of `app.metrics.compute_metrics`.
- `POST /api/console/test-ndr` with `{"reason_code", "language", "customer_name"}`: creates a sandbox NDR with the demo key (`create_test_ndr`), starts its conversation with `start_with_ndr`, and answers `201 {"conversation_id", "awb", "chat_url"}`. Without a demo key: `400 NO_DEMO_KEY`.

### The scheduler endpoints

The header `X-Internal-Token` must equal `settings["internal_token"]` (compare with `hmac.compare_digest`). Otherwise `403 FORBIDDEN`.

- `POST /internal/tick`: `200` with the dict of `agent.tick()`.
- `POST /internal/poll`: `200` with the dict of `poll_new_ndrs`. Without a demo key: `400 NO_DEMO_KEY`.

## `app/metrics.py`

```python
compute_metrics(database) -> dict
```

Read `app/db.py` first and use the real column names. Only SQL that also runs on PostgreSQL; do the median in Python.

- `conversations`: all conversations.
- `contacted`: conversations in which the agent sent at least one message.
- `resolved`: conversations in state `resolved`, `closed` or `opted_out`. The agent finished them without the desk.
- `rescued`: conversations whose outcome is `reattempt`, `address_update` or `prepaid`. The delivery was saved.
- `rescued_percent`: `100 * rescued / contacted`, one decimal, 0.0 when nobody was contacted.
- `needs_human`: conversations in state `needs_human` or `human`.
- `median_minutes_to_resolve`: the median, over conversations that have a `resolved_at`, of the minutes from creation to `resolved_at`. One decimal. `None` when there is none.
- `by_outcome` and `by_state`: counts per outcome (without the empty outcome) and per state.

## `app/poller.py`

```python
poll_new_ndrs(agent, client, tms_api_key, cursor, max_new=20, max_pages=3) -> dict
```

It reads open NDRs from the TMS, page by page, and starts a conversation for each one that has none yet.

- `cursor` is a dict that the caller keeps between calls, for example `{"page": 1}`. The poll starts at `cursor["page"]`.
- It fetches each page with `client.request("GET", "/v1/ndr?status=open&page=<n>&per_page=50", low_priority=True)`, so live conversations keep priority on the rate limit.
- For every item it calls `agent.start_with_ndr(item, tms_api_key)`. Only results with `created` true count as started.
- It stops when `max_new` conversations were started in this call, or `max_pages` pages were read, or the list ended.
- The cursor only moves past a page when every item of that page was handled. When the list ended (`next_page` is null) the cursor goes back to 1, so the next calls sweep the list again. Old NDRs can close and shift the pages, and the sweep catches what a shift made us miss.
- It returns `{"seen": items looked at, "started": conversations started, "page": the cursor page after the call}`.
- A `TmsError` ends the poll quietly: return what was done so far, with `"error"` set to the error code or status. The next scheduler call tries again.

`create_app` keeps one cursor dict for the app.

## `app/main.py`

Builds the real app from environment variables and exposes it as `app` for gunicorn (`gunicorn app.main:app`). No work at import time except reading the environment and building the objects.

| Variable | Meaning | Default |
|---|---|---|
| `DATABASE_URL` | `sqlite:///...` or `postgresql://...` | `sqlite:///data/ndr.db` (create the folder) |
| `TMS_BASE_URL` | the TMS | the `DEFAULT_BASE_URL` of the client |
| `EVAL_HOOKS` | `1` turns the test hooks on | off |
| `CONSOLE_PASSWORD` | the desk password | required: raise a clear error when missing |
| `SECRET_KEY` | signs the session cookie | required |
| `INTERNAL_TOKEN` | the scheduler's token | required |
| `DEMO_TMS_API_KEY` | the key of the demo tenant for the poller and the test NDR button | none |
| `POLL_MAX_NEW`, `POLL_MAX_PAGES` | poller limits | 20, 3 |
| `REMINDER_AFTER_SECONDS`, `HANDOFF_AFTER_SECONDS`, `OPS_CONTACT` | agent settings | the agent's defaults |

The `TmsClient` objects it makes use `timeout_seconds=5.0` and `max_attempts=4`, so that one chat message cannot hang for a minute.

`.env.example` lists every variable with a one-line comment and a harmless example value. `requirements.txt` holds `flask`, `gunicorn` and `psycopg[binary]`, each with a lower version bound.

## Tests

`unittest`, at least 25 new test methods, Flask's test client, `tests.fake_tms.FakeTms`, an in-memory database and a fake clock. Cover every route, every error code above, the login guard, the token guard, the metrics numbers, and the poller's cursor, limits and "no conversation twice" rule.
