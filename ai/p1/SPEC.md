# SPEC P1: the TMS client and a fake TMS for tests

## Why this piece exists

This repo is a contest build: a chat agent that rescues failed deliveries for a courier company (Dellivery). Every later piece talks to the Dellivery TMS API through the client built here.

The API has three traps:

1. It allows 30 requests a minute per API key. Above that it answers 429.
2. It fails at random with 500, and it sometimes applies a write but loses the answer.
3. A courier is penalised when the same re-attempt is booked twice. The TMS only removes duplicates when the retry carries the same `Idempotency-Key` header.

So the client must pace itself, retry the right failures, and never repeat a write under a new key.

The owner of this repo must explain every line of this code in an interview. Write plain, boring, readable code.

## Deliverables (exactly these files)

- `app/__init__.py` (empty)
- `app/tms_client.py`
- `tests/__init__.py` (empty)
- `tests/fake_tms.py`
- `tests/test_tms_client.py`

Do not create, edit or delete anything else. Do not touch `ai/`, `scripts/`, `fixtures/`, `docs/`.

## Rules

- Work only inside this folder. Do not edit `ai/p1/SPEC.md` or `ai/p1/check.py`.
- No git commands. No network except `127.0.0.1`.
- Python standard library only. The code must run on Python 3.11 to 3.15.
- No `async`. No metaclasses. No decorators except `@staticmethod`, `@classmethod`, `@property`. No clever one-liners. Names are full words.
- Every function is at most 40 lines. `app/tms_client.py` is at most 300 lines. `tests/fake_tms.py` is at most 340 lines.
- Every class and every function has a docstring of one to three sentences. It says what the thing does and why it exists. Comments explain why, not what.
- No real waiting: every sleep and every clock read in `app/tms_client.py` goes through an injectable function, so tests finish in seconds.
- You are done only when `python3 ai/p1/check.py` prints `CHECK: PASS`.
- If `ai/p1/VERDICT.md` exists and its first line is `VERDICT: FAIL`, fix every finding in it.

## What the real TMS does

Recorded from the live sandbox on 2026-12-25. The raw recording is `fixtures/tms_probe.jsonl` (read it if something here is unclear).

- Auth: header `Authorization: Bearer <key>`. A wrong or missing key gives `401 {"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}}`.
- Every error body has this shape: `{"error": {"code": "...", "message": "..."}}`.
- Random failure: `500 {"error": {"code": "INTERNAL", "message": "Upstream timeout"}}`.
- Rate limit: `429 {"error": {"code": "RATE_LIMITED", "message": "Too many requests"}}` with header `Retry-After: 8` (seconds). There are no other rate-limit headers.
- `GET /v1/ndr?status=open&page=1&per_page=50` gives `{"data": [...], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}`. `per_page` is capped at 50. `next_page` is `null` on the last page. `status=closed` gives an empty list.
- `GET /v1/ndr?awb=X` gives the same envelope with one item in `data`. An unknown AWB gives `200` with an empty `data` list, not a 404.
- One NDR item: `{"ndr_id", "awb", "brand", "reason_code", "courier_remark", "attempt_no", "attempted_at", "payment_mode": "COD", "cod_amount", "customer": {"name", "phone", "preferred_language"}, "address": {"line1", "city", "pincode"}, "items": [{"sku", "name", "qty"}]}`.
- `GET /v1/shipments/{awb}` gives `{"awb", "brand", "status": "NDR", "payment_mode", "cod_amount", "address", "next_attempt": null, "opted_out": false, "timeline": [{"at": "2026-12-25T05:58:16.675Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}]}`. An unknown AWB gives `404 {"error": {"code": "NOT_FOUND", "message": "No such shipment"}}`.
- `GET /v1/pincodes/{pincode}` gives `{"pincode": "600020", "valid": true, "serviceable": true}`. Six digits that are not served: `valid` true, `serviceable` false. Five digits: `valid` false, `serviceable` false. Letters: `404 {"error": {"code": "NOT_FOUND", "message": "No such route"}}`.
- Every write answers `200` with `{"awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out"}`.
- `POST /v1/shipments/{awb}/reattempt {"date": "YYYY-MM-DD", "slot": "morning|afternoon|evening", "note": "..."}` sets `status` to `REATTEMPT_SCHEDULED` and `next_attempt` to `{"date", "slot"}`. It adds the timeline event `REATTEMPT_SCHEDULED` with detail `"<date> <slot>: <note>"`. Errors: `422 SUNDAY` ("No deliveries on Sunday"), `422 BAD_DATE` (the date must lie between today and today plus 3 days, in IST), `422 BAD_SLOT`.
- `POST /v1/shipments/{awb}/address {"line1", "landmark", "city", "pincode"}` replaces the address. `city` is optional: when it is missing the old city stays. Timeline event `ADDRESS_UPDATED` with detail `"<line1>, <pincode>"`. Errors: `422 BAD_PINCODE` (not 6 digits), `422 NOT_SERVICEABLE`.
- `POST /v1/shipments/{awb}/payment-mode {"mode": "prepaid"}` sets `payment_mode` to `PREPAID_PENDING` and `payment_link` to `https://pay.dellivery.example/<awb>`. Timeline event `PAYMENT_LINK_SENT` with the link as detail. Any other mode: `422 BAD_MODE`.
- `POST /v1/shipments/{awb}/rto {"reason": "..."}` sets `status` to `RTO_CONFIRMED`. Timeline event `RTO_CONFIRMED` with the reason as detail.
- `POST /v1/shipments/{awb}/opt-out {}` sets `opted_out` to true. Timeline event `CUSTOMER_OPTED_OUT` with an empty detail. After that, a re-attempt gives `409 {"error": {"code": "OPTED_OUT", "message": "Customer opted out of messages"}}`.
- Idempotency: a write that carries an `Idempotency-Key` seen before returns the stored answer of the first request with that key, and changes nothing. This holds even when the body differs. A write with a new key, or with no key, is applied again and adds a second timeline event. That second event is the double booking we must never cause.
- `POST /v1/sandbox/ndr {"reason_code", "language", "customer_name"}` answers `201` with a new NDR item. `customer.preferred_language` takes the given language.
- `POST /v1/webhooks {"url"}` registers a webhook. Its answer was not recorded yet.

## Part A: `app/tms_client.py`

Module constant: `DEFAULT_BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"`.

### `class TmsError(Exception)`

`TmsError(message, status=None, code=None, retryable=False)` with attributes `status` (HTTP status, or `None` for a network error), `code` (the TMS error code such as `"SUNDAY"`, or `None`) and `retryable` (true when trying again later can help).

### `class RateLimiter`

A sliding-window limiter. It remembers the time of each call it allowed. It is simpler than a token bucket and it is safe whatever window the server uses.

```python
RateLimiter(limit=28, window_seconds=60.0, reserve=10, clock=time.monotonic, sleep=time.sleep)
acquire(low_priority=False) -> float
```

- A normal call is allowed when fewer than `limit` calls were allowed in the last `window_seconds`.
- A low-priority call is allowed when fewer than `limit - reserve` calls were allowed in the last `window_seconds`. The background poller uses this, so that live customer conversations always find free room.
- When a call is not allowed yet: work out how long until enough old calls leave the window, call `sleep(that many seconds)`, then check again. Repeat until allowed. Then record the call time (read from `clock`) and return.
- The return value is the total number of seconds passed to `sleep` (0.0 when there was no wait).
- A `threading.Lock` guards the stored times. Never sleep while holding the lock.
- All time comes from `clock` and all waiting goes through `sleep`. Do not call `time.time()` or `time.sleep()` directly.

### `limiter_for(api_key) -> RateLimiter`

Returns one shared `RateLimiter` (default settings) per API key for the whole process. Calling it twice with the same key returns the same object. A module-level dict guarded by a lock holds them. Reason: every thread that uses the same key must share one budget.

### `shipment_matches(shipment, kind, expected) -> bool`

A pure function. It tells whether a shipment (as returned by `GET /v1/shipments/{awb}`) already shows a write.

- `kind == "reattempt"`: `status` is `REATTEMPT_SCHEDULED` and `next_attempt` equals `{"date": expected["date"], "slot": expected["slot"]}`.
- `kind == "address"`: the shipment address has the same `line1`, `landmark` and `pincode` as `expected`.
- `kind == "prepaid"`: `payment_mode` starts with `PREPAID`.
- `kind == "rto"`: `status` is `RTO_CONFIRMED`.
- `kind == "opt_out"`: `opted_out` is `True`.
- Any missing field means `False`. It never raises.

### `class TmsClient`

```python
TmsClient(api_key, base_url=DEFAULT_BASE_URL, limiter=None, max_attempts=5,
          timeout_seconds=10.0, sleep=time.sleep, random_fraction=random.random)
```

When `limiter` is `None` the client uses `limiter_for(api_key)`.

#### `request(method, path, body=None, idempotency_key=None, low_priority=False) -> dict`

The one place where pacing, retries and errors live. `path` starts with `/` and may contain a query string.

1. A `POST` whose path starts with `/v1/shipments/` needs a non-empty `idempotency_key`. Without one, raise `ValueError` before sending anything.
2. Before every attempt, call `limiter.acquire(low_priority)`. Every attempt is one HTTP request and each one counts against the limit.
3. Send JSON. Headers: `Authorization: Bearer <api_key>`, `Accept: application/json`, `Content-Type: application/json` when `body` is not `None`, and `Idempotency-Key` when a key is given. The same key goes on every retry of the call. Use `timeout_seconds` as the socket timeout.
4. A 2xx answer: return the parsed JSON.
5. A 429 answer: wait for the number of seconds in `Retry-After` (2.0 when the header is missing or not a number), then try again.
6. A 5xx answer, a timeout or a connection error: wait for the backoff time, then try again. After `n` failed attempts the backoff is `min(8.0, 0.5 * 2 ** (n - 1)) * (0.5 + 0.5 * random_fraction())`. With `random_fraction` fixed at 1.0 the waits are 0.5, 1.0, 2.0, 4.0.
7. Any other 4xx answer: raise `TmsError` at once with `status`, `code` (from the error body when present) and `retryable=False`. Do not retry.
8. At most `max_attempts` HTTP requests per call. After the last failed attempt do not wait; raise `TmsError` with `retryable=True` and the last status (`None` for a network error).
9. All waiting goes through the injected `sleep`.
10. Log one INFO line per attempt on `logging.getLogger("tms")`: method, path, status or error name, attempt number. Never log the API key. Never log request or response bodies.

Build URLs with `urllib.parse.quote` for AWBs and pincodes.

#### Wrappers (exact names)

| Method | Call | Returns |
|---|---|---|
| `get_ndr(awb)` | `GET /v1/ndr?awb=<awb>` | the first item of `data`, or `None` when `data` is empty |
| `iter_ndr(status="open", max_pages=None, low_priority=True)` | `GET /v1/ndr?status=<status>&page=<n>&per_page=50`, from page 1, following `next_page` until it is `null` or `max_pages` pages were read | a generator of NDR items |
| `get_shipment(awb)` | `GET /v1/shipments/<awb>` | the shipment |
| `check_pincode(pincode)` | `GET /v1/pincodes/<pincode>` | the answer. A 404 means the text is not a pincode: return `{"pincode": pincode, "valid": False, "serviceable": False}` instead of raising |
| `schedule_reattempt(awb, date, slot, note, idempotency_key)` | `POST /v1/shipments/<awb>/reattempt` with `{"date", "slot", "note"}` | the write answer |
| `update_address(awb, line1, landmark, city, pincode, idempotency_key)` | `POST /v1/shipments/<awb>/address` with `line1`, `landmark`, `pincode`, and `city` only when `city` is not `None` | the write answer |
| `set_prepaid(awb, idempotency_key)` | `POST /v1/shipments/<awb>/payment-mode` with `{"mode": "prepaid"}` | the write answer |
| `confirm_rto(awb, reason, idempotency_key)` | `POST /v1/shipments/<awb>/rto` with `{"reason"}` | the write answer |
| `opt_out(awb, idempotency_key)` | `POST /v1/shipments/<awb>/opt-out` with `{}` | the write answer |
| `register_webhook(url)` | `POST /v1/webhooks` with `{"url"}` | the answer |
| `create_test_ndr(reason_code, language, customer_name)` | `POST /v1/sandbox/ndr` | the new NDR item |

#### Write safety

The five shipment writes go through one private helper. When `request` raises a `TmsError` with `retryable=True` (all attempts failed), the helper reads the shipment once with `get_shipment(awb)`. If `shipment_matches(shipment, kind, expected)` is true, the write did land: return the shipment. Otherwise, or when the read fails too, raise the original error. A non-retryable error (422, 409, 404) is raised as it is.

## Part B: `tests/fake_tms.py`

A local HTTP server that behaves like the real TMS. Later pieces reuse it, so match the section "What the real TMS does" exactly.

```python
class FakeTms:
    API_KEY = "test-key"
    def __init__(self, ndr_events=None, today=None, serviceable_pincodes=("600020", "400021", "560038")): ...
    def start(self) -> str          # starts the server on 127.0.0.1 with a free port; returns e.g. "http://127.0.0.1:54321"
    def stop(self) -> None
    def fail_next(self, count, status=500) -> None       # the next `count` requests get this status; nothing is applied
    def lose_response_next(self, count) -> None           # the next `count` shipment writes are applied, but answered with 500
    def rate_limit_next(self, count, retry_after=8) -> None   # the next `count` requests get 429 with a Retry-After header
    def shipment(self, awb) -> dict                       # direct read of a stored shipment, for assertions
    requests: list    # one dict per received request, in arrival order: {"method", "path", "idempotency_key"}
```

- `ndr_events` is a list of NDR items in the format above. Each one also creates its shipment (status `NDR`, a `DELIVERY_FAILED` timeline event whose detail is the reason code, `next_attempt` null, `opted_out` false, `payment_link` null).
- `today` is a function with no arguments that returns a `datetime.date`. The default is today's date in IST. The re-attempt rules use it, so tests can fix the date.
- `http.server.ThreadingHTTPServer` in a daemon thread. One lock guards all state. No request logging to the console.
- The injected failures (`rate_limit_next`, then `fail_next`) are checked before auth and before everything else. `lose_response_next` only affects shipment writes: the write is applied and stored under its `Idempotency-Key`, then the answer is `500 INTERNAL`.
- A replayed `Idempotency-Key` returns the stored answer and changes nothing, exactly like the real TMS.
- `POST /v1/sandbox/ndr` creates an NDR item and its shipment with an AWB of `"DLVS"` plus 8 random hex characters, and answers 201.
- `POST /v1/webhooks` answers `201 {"id": "wh_1", "url": <url>}`.
- After an opt-out, every other shipment write on that shipment answers `409 OPTED_OUT`. A second opt-out still answers 200.
- An unknown path answers `404 {"error": {"code": "NOT_FOUND", "message": "No such route"}}`.

## Part C: `tests/test_tms_client.py`

`unittest`, at least 14 test methods, run with `python3 -m unittest discover -s tests -t .`. The whole run takes under 20 seconds. Use `FakeTms` and a small fake clock, with no real sleeping. Cover at least:

1. A read succeeds.
2. Two 500s then success: three requests, and the client waited twice.
3. Five 500s: `TmsError` with `retryable=True` after exactly five requests.
4. A 422 is not retried and carries its code.
5. A 429 waits for `Retry-After`.
6. A lost response on a re-attempt leaves exactly one `REATTEMPT_SCHEDULED` event in the timeline.
7. When every attempt of a write loses its response, the verify read turns it into success.
8. A shipment write without a key raises `ValueError` and sends nothing.
9. `iter_ndr` walks 120 events over three pages.
10. `get_ndr` returns `None` for an unknown AWB.
11. `check_pincode` for 5 digits and for letters.
12. The limiter's sliding window with a fake clock.
13. The limiter's low-priority reserve.
14. The API key never appears in the log output.

## Amendments after the first verdict (2026-12-25)

The independent verifier found gaps in this SPEC. A second recording, `fixtures/tms_probe_extra.jsonl`, settled the open facts. These amendments override the text above where they differ.

### More facts about the real TMS

- `GET /v1/shipments/{awb}` has no `payment_link` field at all until the shipment is switched to prepaid. After the switch the field holds the link. Write answers always have the field (null or the link).
- `GET /v1/ndr?awb=X` answers `per_page: 1` and `total` equal to the number of matches (1 or 0). The item has one extra field, `"status"`, which is `"open"` or `"closed"`.
- An NDR is closed once its shipment status is `REATTEMPT_SCHEDULED` or `RTO_CONFIRMED`. A closed NDR leaves the `status=open` list and shows up in the `status=closed` list. An address change, a prepaid switch or an opt-out leaves the NDR open.
- Items in the paged lists (`status=open` and `status=closed`) have no `status` field.
- A replayed write (same `Idempotency-Key`) carries the response header `Idempotent-Replay: true`.

### Changes to `app/tms_client.py`

1. `shipment_matches`, kind `"address"`: when `expected` holds a `city` that is not `None`, the shipment's city must equal it too. Without this a city-only correction that never landed would be reported as done.
2. `request()`: a given `idempotency_key` must fully match `[A-Za-z0-9._:-]{1,80}`. Anything else raises `ValueError` before anything is sent. A key with a line break or with non-ASCII text would otherwise fail inside the HTTP library and look like a network error.
3. `request()`: catch `ValueError` only around parsing the JSON answer. An error raised while the request is built must not be retried.
4. `Retry-After` is capped at 30 seconds, so that a bad header cannot block a thread for minutes.

### Changes to `tests/fake_tms.py`

5. Match the five facts above: `payment_link` absent from `GET /v1/shipments/{awb}` until prepaid; the `?awb=` envelope with `per_page: 1`, the right `total` and the item `status`; closed NDRs move from the open list to the closed list; the `Idempotent-Replay: true` header on replays.
6. No trick that relies on a function returning `None` by accident. Call `_add_event` on its own line and return the result explicitly.

### Changes to `tests/test_tms_client.py`

7. The log test must include a failed attempt and a shipment write, and must assert that request and response bodies stay out of the log.
8. Add tests for amendments 1 to 4.
