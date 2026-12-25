# Points for the verifier of piece P2

The checks cannot judge these. Judge each one by reading the code and by trying things.

1. The code is plain and readable: full-word names, no clever one-liners, docstrings that say what and why. A data engineer with one year of Python must be able to explain every function.
2. No double booking is possible. Trace every path from a customer message to a TMS write: one decision, one `Idempotency-Key`, the key stored in `tms_writes` before the call, and no path that sends a second write for the same decision. Try to break it: two messages at once, a yes after a failure, a restart between the insert and the call.
3. Nothing is written to the TMS without a clear yes from the customer, except the opt-out.
4. No reply can promise a refund, a discount or free delivery. Read every template in all four languages.
5. The Hindi and Hinglish texts are natural and polite. The Tamil texts are correct Tamil: translate each one back to English in your head and report any that is wrong, rude or unclear.
6. No message text, name, phone, address, pincode or API key can reach a log line or an event detail.
7. The phone number is never stored, only its hash.
8. `understand` follows the order of rules in the SPEC. Look for likely customer messages that it gets badly wrong (for example an opt-out read as abuse, or a re-attempt read as a cancellation) and list them as notes, with the text.
9. The SQL in `app/db.py` and `app/agent.py` would run unchanged on PostgreSQL through `psycopg` with `%s` placeholders.
10. The date rules are right at the edges: Saturday evening asking for tomorrow, a request late at night IST, a request 3 days ahead that lands on a Sunday.
11. The unit tests are real tests, do not read `pack/`, and cover the branches of `receive`.
12. Only the files the SPEC allows were created or changed.
