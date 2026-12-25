VERDICT: PASS

What was run: `python3 ai/p3/check.py` prints `CHECK: PASS` (89 ok, 0 failed). `python3 -m unittest discover -s tests -t .` runs 149 tests, OK. `python3 ai/p2/check.py` prints `CHECK: PASS`. In addition, small in-memory probes were run against the fake TMS; findings that come from a probe say so. PostgreSQL and the real TMS were not tried: statements about them come from reading the code. There are no earlier verdicts for this piece.

No finding is a must fix.

## Findings

1. **should fix** - `app/poller.py:12-17`, `app/poller.py:43`: one malformed NDR blocks the poller for good. Only `TmsError` is caught. When `start_with_ndr` raises anything else, `/internal/poll` answers 500, the cursor stays on that page, and every later poll stops at the same item. Probed with five NDRs, the second one with `phone: null` (and again with `address: null`): three polls all raised, and NDRs 3 to 5 never got a conversation. The 2,000 sample events have none of these gaps, so this is not a must fix. Suggested: catch the exception per item, log only its type and the `ndr_id`, count the item as seen and go on.

2. **should fix** - `app/web.py:78-82`, used by `app/web.py:241`: `POST /api/console/test-ndr` answers `401 TMS_UNAUTHORIZED` when the TMS refuses the demo key (probed). On the console routes a 401 means "log in first", and the P5 SPEC shows the login form on every 401, so a bad demo key would look like a lost session. The SPEC defines the 401 mapping only for the start hook. Suggested: on this console route answer 502 for a refused demo key.

3. **should fix** - `app/web.py:82`, `app/web.py:241`: when the TMS refuses the input of `test-ndr` with a 422, the answer is `502 TMS_UNAVAILABLE` with "try again later" (probed). Trying again cannot help. Suggested: answer 400 `BAD_REQUEST` on this route when the TMS status is 422. For the start hook the 502 is what the SPEC asks.

4. **note** - `app/agent.py:134-146`: `_create` stores the conversation before it sends the opener. A crash in between leaves a conversation without a message. The poller then sees `created: false`, and `tick` skips it because it has no last message, so that customer is never contacted. Probed with an item that has no `name`: the first poll raised, later polls passed, and that conversation stayed `open` with 0 messages. This is P2 code that this piece may not change, but the poller now depends on it.

5. **note** - `app/main.py:61`: `DEMO_TMS_API_KEY` is not checked at start. With a trailing newline, which is common with secret stores, the app starts and every poll then answers 500 (probed). Stripping the value, or failing at start with a clear message, would be kinder.

6. **note** - `app/web.py:270`: the session cookie is HttpOnly and SameSite=Lax but not `Secure`, and sessions have no server-side end. A copied cookie still opened the console after logout (probed). This follows from Flask's signed session, which the SPEC asks for. On Cloud Run, `SESSION_COOKIE_SECURE` would be sensible. The login also has no limit on password guesses.

7. **note** - `app/main.py:69` with `app/agent.py:87`: the INFO level is on, so the conversation id is in many log lines. P2 allows logging ids, but this SPEC calls the id the secret of the chat link, so whoever reads the logs can open the chats. No key, password, scheduler token, message text, name or address was found in any log call.

8. **note** - `app/agent.py:131`: the SPEC says the id is random and 64 bits long. It is the first 16 hex digits of a `uuid4`, and the 13th digit is always `4` (probed), so 60 bits are random. That is still far beyond guessing. `secrets.token_hex(8)` would match the text. P2 code.

9. **note** - `app/web.py:85-93`: two answers are not JSON. A path with a double slash such as `/api//console/metrics` gets a 308 redirect with a small HTML body, and `OPTIONS` answers with an empty HTML body (both probed). Neither is an error page or leaks anything, and the redirect target is guarded.

10. **note** - `app/web.py:46-54`: a NUL character is refused in body fields but not in the conversation id of the path or in the list filters. PostgreSQL cannot take NUL in text, so there the answer should be a JSON 500 instead of 404 or an empty list. Not tried on PostgreSQL.

11. **note** - `app/main.py:75`: with a `postgresql://` URL, importing `app.main` connects to the database and creates the tables. The SPEC allows building the objects at import. There is no TMS call: an import with sockets blocked worked with SQLite. `app/db.py` never reconnects, so a dropped PostgreSQL connection would break every route except `/healthz` until a restart.

12. **note** - `app/agent.py:119`, `app/web.py:249`: the start lock, the conversation locks, the cursor and the rate limiter live in one process. With two gunicorn workers or two Cloud Run instances, the `UNIQUE (tenant, ndr_id)` constraint still prevents a second conversation, but the loser of the race gets an exception and a 500. Deploy with one worker (threads are fine) and at most one instance.

13. **note** - `app/web.py:249`, `app/poller.py:24`: with 2,000 open NDRs (40 pages) and 3 pages per call, one sweep of known NDRs takes about 14 calls, so a new NDR on a late page can wait about 14 minutes. A restart also begins again at page 1. This is the design of the SPEC. Raise `POLL_MAX_PAGES` if it matters.

14. **note** - `app/main.py:72-74`: the values 5.0 seconds and 4 attempts are as specified, but they do not strictly keep a chat message under a minute. A failed write is followed by a shipment read with its own 4 attempts, `Retry-After` can add up to 30 seconds per wait, and the limiter can wait for its window.

15. **note** - `app/web.py:274`: Cloud Run is known to reserve some paths that end in `z`, so `/healthz` may not be reachable from outside, although probes inside the container work. The path is what the SPEC asks. Check it after the first deployment.

16. **note** - `app/web.py:201-204`, `app/web.py:207-210`, `app/web.py:219`: small additions to the SPEC, all reasonable. Takeover and handback answer the real state, so an opted-out conversation answers `opted_out` instead of `human`. A desk message to an opted-out customer is `409 OPTED_OUT`.

17. **note** - `tests/test_web.py:198`, `app/main.py:67`: untested cases are an unknown id on takeover, handback and desk message (probed: all 404 `CONVERSATION_NOT_FOUND`), the TMS failures of `test-ndr`, and everything in `app/main.py`, which only `check.py` covers.

## The points of VERIFY.md

1. Readable code: yes. Short functions, plain names, comments that give reasons.
2. Hooks: exactly the documented keys, and the write is finished before the answer. No background thread.
3. Secrets: none in any answer or log call. See finding 7 for the chat id.
4. Console guard: one `before_request` guard by path prefix, so later routes are covered. Only login is exempt.
5. `hmac.compare_digest`: used for the password and the token, on bytes, so non-ASCII input is safe.
6. Errors: every error probed was JSON without details, including broken UTF-8, 60,000 nested brackets, unknown ids and TMS failures. See finding 9 for the redirect.
7. Poller:
   - Page that fills `max_new` half way: the cursor stays and the page is read again.
   - Last page: the cursor goes back to 1.
   - TMS error in the middle: the cursor stays on the failed page and finished work is reported.
   - NDRs that close between polls: the next sweep finds what the shift hid.
   - It cannot loop forever (`max_pages`) or start two conversations (lock and `UNIQUE`). The exceptions to "never skips" are findings 1 and 4.
8. Metrics: they match the definitions, the SQL is plain and should run on PostgreSQL, and the median is done in Python.
9. `app/agent.py`: only the allowed change. `start` returns exactly `conversation_id` and `messages`.
10. `app/main.py`: no TMS call at import, and each of the three required variables is named when it is missing (probed). See finding 11 for PostgreSQL.
11. Tests: real tests that cover every route and every error code of the SPEC. Gaps are in finding 17.
12. Files: only allowed files among the deliverables. The other changes in the working tree (`ai/p2/run.log`, `ai/p3/run.log`, `ai/p3/check-round1.txt`, `ai/p5/`) are in `ai/`. The logs and the check output come from `ai/run_piece.sh`; `ai/p5/` holds only the SPEC of a later piece. Git cannot show who wrote them.
