VERDICT: FAIL

There are two must-fix findings. Everything else is sound.

## What was run

- `python3 ai/p1/check.py` on Python 3.15.2: `CHECK: PASS`, every line ok.
- `python3 -m unittest discover -s tests -t .`: 16 tests, OK, 0.337 s.
- An extra script to exercise the edge cases below was refused by the permission mode. The findings therefore come from reading the code and comparing it with `fixtures/tms_probe.jsonl`. They were not reproduced by running.
- No Python 3.11 is installed here, so requirement 10 was judged by reading only.

## Findings

1. **must fix** - `app/tms_client.py:97-106`, used at `app/tms_client.py:245-248` and `277`. The verify read can report success wrongly for an address change.
   - `shipment_matches` compares `line1`, `landmark` and `pincode`, but never `city`, although `update_address` passes a body that holds the city.
   - Example: the shipment already has the same line1, landmark and pincode, and the call only corrects the city. All five attempts fail and nothing is applied. The verify read still matches, and the caller gets a success with the old city.
   - `fixtures/tms_probe.jsonl:32-33` records exactly this kind of city-only change.
   - The code follows the letter of the SPEC, which lists only three fields, so this is a gap in the SPEC too. Fix: when `expected` has a `city`, compare it as well, and add a test. The SPEC owner should amend the `kind == "address"` line. `check.py` passes no city to `shipment_matches`, so it would still pass.

2. **must fix** - `tests/fake_tms.py:175` and `289-294`. `GET /v1/shipments/{awb}` in the fake has a `payment_link` field that the real answer does not have.
   - The SPEC field list and all five recorded shipment reads (`fixtures/tms_probe.jsonl:9, 23, 34, 42, 46`) have no `payment_link`. Only write answers have it. No read after a prepaid switch was recorded.
   - This matters because `set_prepaid` returns the GET shipment when the verify read succeeds (`app/tms_client.py:278`). Later code that reads `answer["payment_link"]` would pass against the fake and could raise `KeyError` against the real TMS.
   - Fix: keep `payment_link` in the stored shipment, as Part B asks, but leave it out of the GET answer.

3. **should fix** - `tests/fake_tms.py:186-195`. The `?awb=` answer differs from the recording. The real TMS answers `per_page: 1` and adds `"status": "open"` to the item (`fixtures/tms_probe.jsonl:8`), and an unknown AWB also gives `per_page: 1` (line 11). The fake answers `per_page: 50` and no `status`. The SPEC text says only "the same envelope", so it hides this difference.

4. **should fix** - `app/tms_client.py:196-198`. `except ValueError` is too wide. It is meant for a body that is not JSON, but it also catches errors raised while the request is being built.
   - An idempotency key with a line break, or with characters outside Latin-1 (for example Hindi text), makes `http.client` raise `ValueError` or `UnicodeEncodeError` before anything is sent.
   - The client then treats a caller mistake as a network error: five attempts, five limiter slots, about 7.5 s of backoff, a verify read, and an error with `retryable=True` that can never succeed.
   - Fix: catch `ValueError` only around parsing the answer, or validate the key in `request`.

5. **should fix** - `tests/test_tms_client.py:156-161`. The log test covers one successful read only. It has no failed attempt, no write, and no check that request or response bodies stay out of the log. `check.py` covers those cases, but the delivered tests do not.

6. **should fix** - `tests/fake_tms.py:224-236` and `239-241`. `failure = self._add_event(...)` relies on `_add_event` having no return statement, so that `None` means success. The docstring admits the trick. It is hard to explain in an interview, which is the SPEC's own test for readability. Fix: call `_add_event` on its own line and write `return None`.

7. **note** - `app/tms_client.py:90-96` and `107-112`. The verify read proves the state of the shipment, not that this call caused it. If the same date and slot were booked earlier under another key, a write that never landed is reported as success and its new `note` is lost. The same holds for an earlier RTO with another `reason`. This is what the SPEC asks for, and it causes no double booking.

8. **note** - `app/tms_client.py:188`. `urlopen` follows redirects by itself. A 301, 302 or 303 answer to a POST is re-sent as a GET without the body, and a JSON answer to that GET would be returned as a successful write. The `Authorization` header is also sent to the new address. No redirect was recorded, so the risk is low.

9. **note** - `app/tms_client.py:116-124`. `Retry-After` has no upper limit. A very large value from a proxy would block the calling thread for that long. The SPEC sets no limit.

10. **note** - `app/tms_client.py:272-276`. The verify read goes through `get_shipment`, which has its own five attempts. One write can therefore send ten requests. Each `request` call stays within `max_attempts`, as the SPEC says, but callers in a live chat should know the worst case.

11. **note** - `tests/fake_tms.py:203-214`. The recording shows an `idempotent-replay` response header on replays (`fixtures/tms_probe.jsonl:20, 21, 37`). The fake does not send it. The SPEC does not mention it and the client does not use it.

12. **note** - `tests/fake_tms.py:247-250`. `date.fromisoformat` on Python 3.11 and later also accepts `20261226` and `2026-W52-6`. The fake would book those, while the SPEC documents only `YYYY-MM-DD`. What the real TMS does with them was not recorded.

13. **note** - `tests/test_tms_client.py:164-193`. No test uses the limiter from several threads, and no test covers a timeout, a refused connection or a missing `Retry-After`. The SPEC does not list these cases. `check.py` covers all of them except the threads.

14. **note** - `ai/p1/check.py:221`. The check lets functions reach 42 lines while its label and the SPEC say 40. No delivered function comes near the limit.

## Requirement by requirement

1. Plain and readable code: met, except finding 6. Names are full words and every class and function has a docstring.
2. The fake matches the SPEC and the recording: **not met**, findings 2 and 3. The recorded error codes, messages and event names do match.
3. The limiter is thread-safe and never sleeps while holding its lock: met by reading. `_try_to_record` checks and records under one lock (`app/tms_client.py:66-75`), and the sleep is outside it (line 61). It was not stress-tested.
4. Logs never hold the key or a body: met. There is one log call (`app/tms_client.py:162`). It prints the method, path, status or exception class name, and attempt number.
5. Retry rules: met. One key is used for all attempts, there are at most `max_attempts` requests, there is no wait after the last one (line 172), and a 4xx other than 429 raises at once (lines 169-171).
6. The verify read cannot report success wrongly: **not met**, finding 1. See also finding 7.
7. Real tests that cover the 14 cases: met. All 14 cases have a test with real assertions. Case 14 is thin, finding 5.
8. Sleeps and clock reads only through injected functions: met. `time.sleep` and `time.monotonic` appear only as default arguments (lines 37 and 141).
9. Only the five allowed files: nothing suggests otherwise, but it cannot be proven, because the repo has no commits. The five files date from 11:44 to 11:45. All other project files are older; the newest is `fixtures/pincodes.json` at 11:40:55. The `__pycache__` folders are git-ignored by-products of running the code.
10. Runs on Python 3.11: no newer syntax or library call was found. It was not run on 3.11.
