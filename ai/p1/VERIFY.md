# Points for the verifier of piece P1

The checks cannot judge these. Judge each one by reading the code.

1. The code is plain and readable: full-word names, no clever one-liners, docstrings that say what and why.
2. The fake TMS matches the SPEC section "What the real TMS does", its amendments, and both recordings (`fixtures/tms_probe.jsonl` and `fixtures/tms_probe_extra.jsonl`): error codes, event names, answer shapes, headers.
3. The rate limiter is thread-safe and never sleeps while holding its lock.
4. No log call can ever print the API key or a request or response body.
5. Every retry of one call sends the same Idempotency-Key. There are at most `max_attempts` requests per call and no wait after the last attempt. A 4xx other than 429 is never retried.
6. The verify read after a failed write cannot report success wrongly.
7. The tests are real tests and cover the cases the SPEC lists.
8. Nothing in `app/tms_client.py` sleeps or reads the clock except through the injected functions.
9. Only the files the SPEC allows were created or changed.
10. The code runs on Python 3.11.
