# Points for the verifier of piece P3

The checks cannot judge these. Judge each one by reading the code and by trying things.

1. The code is plain and readable. A data engineer with one year of Python must be able to explain every function.
2. The two contest hooks answer with exactly the documented keys, and the message hook answers only after the agent has finished, including the TMS write. Nothing runs in a background thread.
3. No route leaks a secret: no TMS key, password, token or session secret in any answer, error message or log line. Look at every `jsonify` and every log call.
4. The console guard covers every `/api/console/...` route except login, also routes that a later edit might add (one guard in one place is better than a check per route).
5. Password and token comparisons use `hmac.compare_digest`.
6. Error handling: a bad body, an unknown id or a TMS failure can never produce an HTML error page or a stack trace in the answer.
7. The poller can never start two conversations for one NDR, never skips an NDR for good, and cannot loop forever. Trace the cursor through: a page that fills `max_new` half way, the last page, a TMS error in the middle, NDRs that close between two polls.
8. The metrics match their definitions in the SPEC and the SQL would run on PostgreSQL.
9. The change in `app/agent.py` is only the one the SPEC allows, and `start` still returns exactly `conversation_id` and `messages`.
10. `app/main.py` does no network call at import time and fails with a clear message when a required variable is missing.
11. The unit tests are real tests and cover every route and error code.
12. Only the files the SPEC allows were created or changed.
