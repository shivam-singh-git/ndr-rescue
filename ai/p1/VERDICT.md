VERDICT: PASS

There is no must-fix finding. Two findings should be fixed. Both concern success answers that are not JSON, which no recording shows.

## What was run

- `python3 ai/p1/check.py`: `CHECK: PASS`, every line ok.
- `python3 -m unittest discover -s tests -t .`: 23 tests, OK, 0.500 s.
- Seven in-memory mutations of `app.tms_client`, to see whether the delivered tests notice broken code. Each one was caught by the test meant for it. No file was changed.
- Edge cases against `FakeTms` and a small server on 127.0.0.1, plus a limiter run with 16 threads.
- The error codes, messages, shapes and headers in both recordings were compared with the fake by reading.

## Findings

1. **should fix** - `app/tms_client.py:205-206`. An empty 2xx answer to a shipment write is returned as `{}` and counts as success.
   - Reproduced: a server that answers `200` with no body to a re-attempt got one request, and the caller got `{}`.
   - The SPEC promises "the write answer" for these calls. A caller that reads `answer["status"]` gets a `KeyError`, and nothing has shown that the booking exists.
   - The reason in the comment ("A resend could repeat the write") does not hold here. Shipment writes carry an `Idempotency-Key`, so a resend is safe, and the verify read exists for this doubt.
   - Fix: apply the shortcut only when there is no `idempotency_key`. The webhook case that round 2 asked for keeps working.

2. **should fix** - `app/tms_client.py:207-210`, used by `register_webhook` at `293-295`. A 2xx answer with a body that is not JSON is still sent again.
   - Reproduced: a server that answers `200` with the text `OK` received five webhook registrations, and the caller got a retryable `TmsError`.
   - Round 2 asked only for the empty body, and that is done. This is the same risk in another form: the SPEC says the real webhook answer was not recorded, and this call has no key.
   - Fix: record the real answer before a later piece uses this call, or do not resend a POST without a key once a 2xx has arrived.

3. **note** - `app/tms_client.py:165-179` and `181-182`. The variable `answer` holds the parsed answer on success but the error code on failure, so line 175 reads `code=answer`. The docstring of `_send_once` says so and the behaviour is right, but it is the hardest spot to explain in an interview.

4. **note** - `app/tms_client.py:277-281`. The client does not notice a key that is reused for another shipment.
   - Reproduced: an opt-out for one AWB with a key already used on another AWB returned the other shipment's answer as success, and nothing was applied.
   - This follows from the TMS rule that a replay ignores the new request. Callers must build keys that are unique per decision. `ai/p2/SPEC.md:225` does so.

5. **note** - `app/tms_client.py:277-291`. When all attempts and the verify read fail, the write may still have landed. The caller must try again with the same key, and no docstring says so (round 2, finding 7).

6. **note** - `app/tms_client.py:91-97` and `109-114`. The verify read proves the state of the shipment, not that this call caused it. An earlier booking of the same date and slot, or an earlier RTO with another reason, counts as success. The SPEC asks for this and it causes no double booking.

7. **note** - `app/tms_client.py:163-177` and `286`. A failed write can send ten requests, because the verify read has its own five attempts. With repeated 429 answers each wait can be 30 seconds. Callers in a live chat should know this worst case.

8. **note** - `app/tms_client.py:192`. `urlopen` follows redirects. By reading, a 302 answer to a POST would be re-sent as a GET with the `Authorization` header (reproduced in round 2). No redirect was recorded, so the risk is low.

9. **note** - `app/tms_client.py:227-238`. `iter_ndr` can skip items when NDRs close during the walk, because pages are numbered. The poller must not read "not seen in this walk" as "closed" (round 2, finding 4).

10. **note** - `app/tms_client.py:159`. The key guard compares the method with `"POST"` exactly, so `request("post", ...)` would pass without a key. No wrapper does this.

11. **note** - `app/tms_client.py:147`. An `api_key` of `None`, for example from an unset environment variable, raises a bare `TypeError`. An empty string is accepted and fails later with a 401.

12. **note** - `app/tms_client.py:166`. The log line holds the path, as the SPEC asks. For `check_pincode` the path contains the text that was passed in, so callers should not hand it a whole customer message.

13. **note** - `tests/fake_tms.py:271-284`. The fake accepts other ISO date forms such as `20261226`, because `date.fromisoformat` does. The SPEC documents only `YYYY-MM-DD` and the real behaviour was not recorded.

14. **note** - `tests/fake_tms.py:232-233`. The fake also stores 4xx answers and replays them with `Idempotent-Replay: true`. No recording shows a replayed 4xx, so later pieces should not rely on it.

15. **note** - `tests/test_tms_client.py:222-251`. No delivered test uses the limiter from several threads, or covers a timeout, a refused connection or a missing `Retry-After`. The SPEC does not list these cases. `check.py` covers all but the threads.

## Findings of the earlier rounds

| Finding | Severity | Result |
|---|---|---|
| Round 1, 1. City not compared | must fix | Resolved (`app/tms_client.py:107-108`). |
| Round 1, 2. `payment_link` in shipment reads | must fix | Resolved (`tests/fake_tms.py:185-192`). |
| Round 1, 3. `?awb=` envelope | should fix | Resolved (`tests/fake_tms.py:200-203`). |
| Round 1, 4. `except ValueError` too wide | should fix | Resolved. It covers only the parsing (`app/tms_client.py:207-210`), and keys are validated (lines 161-162). |
| Round 1, 5. Thin log test | should fix | Resolved (`tests/test_tms_client.py:157-168`). |
| Round 1, 6. `_add_event` trick | should fix | Resolved (`tests/fake_tms.py:253-258`, `286-287`, `299-300`, `309-310`). |
| Round 2, 1. City test could not fail | must fix | Resolved (`tests/test_tms_client.py:170-177`). With the city comparison removed, this test now fails. |
| Round 2, 2. `get_ndr("")` returns a stranger's NDR | should fix | Resolved (`app/tms_client.py:220-221`), with a test that fails without the guard. |
| Round 2, 3. Empty 2xx answer is sent again | should fix | Resolved as asked (`app/tms_client.py:205-206`), with a test. The fix is a little too wide: finding 1. |

## Points of VERIFY.md

1. Plain and readable code: met. Names are full words and every class and function has a docstring. Finding 3 is the one weak spot.
2. The fake matches the SPEC and both recordings: met for everything that was recorded. Findings 13 and 14 concern unrecorded behaviour.
3. Limiter thread-safe, no sleep while holding the lock: met. The check and the record share one lock (`app/tms_client.py:67-76`) and the sleep is outside it (line 62). With 16 threads and 80 calls, no window held more than the limit of 20.
4. No key or body in the log: met. The only log call (`app/tms_client.py:166`) prints the method, path, status or exception class name, and attempt number.
5. Same key on every retry, at most `max_attempts` requests, no wait after the last one, no retry on a 4xx other than 429: met (`app/tms_client.py:163-179`).
6. The verify read cannot report success wrongly: met as the SPEC defines it, with the limit in finding 6.
7. Real tests that cover the listed cases: met. All 14 cases and amendments 1 to 4 have a test with real assertions.
8. Sleeps and clock reads only through injected functions: met. `time.sleep` and `time.monotonic` appear only as default arguments (lines 40 and 143).
9. Only the allowed files: nothing suggests otherwise. `git status` shows only `ai/`, `app/` and `tests/` as untracked and no tracked file as changed. The ignored `__pycache__` folders are by-products of running the code. Who wrote each file in `ai/` cannot be proven from here.
10. Runs on Python 3.11: no newer syntax or library call was found by reading. It was not run on 3.11.

The other SPEC rules are met too: standard library only, no async, no decorators, `app/tms_client.py` at 300 lines (the limit), `tests/fake_tms.py` at 336 of 340, and no function over 40 lines.
