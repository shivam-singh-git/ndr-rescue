VERDICT: FAIL

There is one must-fix finding, and it is in the tests. No must-fix bug was found in `app/tms_client.py` or `tests/fake_tms.py`.

## What was run

- `python3 ai/p1/check.py` on Python 3.15: `CHECK: PASS`, every line ok.
- `python3 -m unittest discover -s tests -t .`: 21 tests, OK, 0.420 s.
- In-memory mutations of `app.tms_client`, to see whether the delivered tests notice broken code. No file was changed.
- Edge cases against `FakeTms` and a small local server on 127.0.0.1, plus a limiter run with 16 threads.
- Both recordings were compared with the fake.

## Findings

1. **must fix** - `tests/test_tms_client.py:169-173`. `test_city_only_change_that_never_landed_raises` cannot detect the bug it is named after, so amendment 8 (a test for amendment 1) is not met.
   - Proof: with the city comparison removed from `shipment_matches`, all 21 tests still pass. The mutations for amendment 2 (key pattern) and amendment 4 (cap) are each caught by their test.
   - Cause: the address from `make_event` (line 22) has no `landmark`. `shipment_matches` therefore returns `False` at `app/tms_client.py:105-106`, before it reaches the city comparison at lines 109-110.
   - This is the regression test for must-fix finding 1 of round 1. The client code itself is correct, and `check.py` does cover the case.
   - Fix: first store an address that has a landmark, with a successful `update_address(..., "SBI ATM", "Mumbai", "400021", "key-first")`. Then call `fail_next(5)`, change only the city under a new key, and expect a `TmsError` with `retryable` true. Confirm that the test fails when lines 109-110 are replaced by `return True`.

2. **should fix** - `app/tms_client.py:220-225`. `get_ndr("")` can return another customer's NDR.
   - It sends `/v1/ndr?awb=`. Against the fake it returned the first open NDR (`DLV000000`), because `parse_qsl` drops the empty value (`tests/fake_tms.py:177`, `207`).
   - What the real TMS does with an empty `awb` was not recorded. The result would include a stranger's name, phone and address, so the client should not depend on it.
   - Fix: return `None` for an empty AWB, or check that the returned item has the AWB that was asked for.

3. **should fix** - `app/tms_client.py:209-212`, used by `register_webhook` at `293-295`. A 2xx answer without a JSON body is treated as a network error and sent again.
   - Reproduced: a server that answers `204` to `POST /v1/webhooks` received five registrations, and the caller got `TmsError(retryable=True)`.
   - The SPEC says the real webhook answer was not recorded, so an empty body is possible. This call has no `Idempotency-Key`, so each retry may register the hook again.
   - Fix: return `{}` for a 2xx with an empty body, or record the real answer before a later piece uses this call.

4. **note** - `app/tms_client.py:227-238`. `iter_ndr` skips items when NDRs close during the walk.
   - Reproduced: five NDRs of page 1 were closed after page 1 was read. The walk then missed five NDRs that were still open.
   - This follows from the page numbers the SPEC asks for. The next poll picks them up if it starts at page 1 again. The poller must not take "not seen in this walk" to mean "closed".

5. **note** - `app/tms_client.py:196`. Redirects are still followed (round 1, finding 8).
   - Reproduced: a `302` answer to an opt-out was re-sent as a GET, with the `Authorization` header, and the JSON of the landing page was returned as a successful write.
   - No redirect was recorded and the default URL is https, so the risk is low.

6. **note** - `app/tms_client.py:93-99` and `111-116`. The verify read proves the state of the shipment, not that this call caused it (round 1, finding 7). An earlier booking of the same date and slot, or an earlier RTO with another reason, counts as success. The SPEC asks for this and it causes no double booking.

7. **note** - `app/tms_client.py:277-291`. When all attempts and the verify read fail, the write may still have landed. The caller gets `retryable=True` and must try again with the same `Idempotency-Key`. No docstring says so. A new key at that point would cause the double booking this piece exists to prevent.

8. **note** - `app/tms_client.py:42-44`. `RateLimiter(limit=5)` raises `ValueError`, because the default `reserve` is 10. The SPEC does not mention this. The guard is sensible, since a low-priority call could otherwise never pass, but callers with a small limit must also pass `reserve`.

9. **note** - `app/tms_client.py:149`. An `api_key` of `None`, for example from an unset environment variable, raises a bare `TypeError` from `re`. An empty string is accepted and only fails later with a 401.

10. **note** - `tests/fake_tms.py:271-284`. The fake still books dates such as `20261226` (reproduced; round 1, finding 12). The SPEC documents only `YYYY-MM-DD`, and the real behaviour was not recorded. A later piece with a wrong date format would pass against the fake.

11. **note** - `tests/fake_tms.py:232-233`. The fake also stores 4xx answers under their key and replays them with `Idempotent-Replay: true`. The SPEC wording allows it, but neither recording shows a replayed 4xx. Do not rely on it.

12. **note** - `tests/test_tms_client.py:203-232`. No delivered test uses the limiter from several threads, or covers a timeout, a refused connection or a missing `Retry-After`. The SPEC does not list these cases. `check.py` covers all but the threads.

## Findings of round 1

| Round 1 finding | Severity | Result |
|---|---|---|
| 1. City not compared | must fix | Code resolved (`app/tms_client.py:109-110`). The requested test does not work: finding 1 above. |
| 2. `payment_link` in shipment reads | must fix | Resolved (`tests/fake_tms.py:185-192`). It matches lines 4 and 14 of the extra recording. |
| 3. `?awb=` envelope | should fix | Resolved (`tests/fake_tms.py:200-203`). |
| 4. `except ValueError` too wide | should fix | Resolved. It now covers only the parsing (`app/tms_client.py:209-212`), and keys are validated (lines 165-166). |
| 5. Thin log test | should fix | Resolved (`tests/test_tms_client.py:156-167`). It has a failed attempt, a write and both body checks. |
| 6. `failure = self._add_event(...)` trick | should fix | Resolved (`tests/fake_tms.py:253-258`, `286-287`, `299-300`, `309-310`). |

The `Retry-After` cap (note 9) and the replay header (note 11) are also done.

## Points of VERIFY.md

1. Plain and readable code: met. Names are full words, every class and function has a docstring, and the longest function has 29 lines.
2. The fake matches the SPEC and both recordings: met for everything that was recorded, including error codes, messages, event names, shapes and headers. Findings 10 and 11 concern unrecorded behaviour.
3. Limiter thread-safe, no sleep while holding the lock: met. The check and the record share one lock (`app/tms_client.py:69-78`) and the sleep is outside it (line 64). With 16 threads and 80 calls, no window held more than the limit of 20.
4. No key or body in the log: met. The only log call (`app/tms_client.py:170`) prints the method, path, status or exception class name, and attempt number.
5. Same key on every retry, at most `max_attempts` requests, no wait after the last one, no retry on a 4xx other than 429: met.
6. The verify read cannot report success wrongly: met as the SPEC defines it, with the limit in finding 6. All 2,000 events in `pack/ndr_events.jsonl` are COD, so the `PREPAID` prefix test does not match a fresh shipment.
7. Real tests that cover the listed cases: **not met**, finding 1. The 14 cases of Part C are covered.
8. Sleeps and clock reads only through injected functions: met. `time.sleep` and `time.monotonic` appear only as default arguments (lines 40 and 145).
9. Only the allowed files: nothing suggests otherwise. `git status` shows only `ai/`, `app/` and `tests/` as untracked, and no tracked file is changed. The author of each file in `ai/` cannot be proven from here.
10. Runs on Python 3.11: no problem found. All three files parse with the 3.11 grammar setting, and no newer library call was seen. No Python 3.11 is installed here, so it was not run on it.
