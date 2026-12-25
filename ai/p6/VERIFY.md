# Points for the verifier of piece P6

The checks cannot judge these. Judge each one by reading the code and by trying things against `tests/fake_tms.py`.

1. The code is still plain and readable. The new rules in `app/understand.py` did not turn it into a maze: a reader can say in which order the rules run and why.
2. Nothing is written to the TMS without a clear yes. Try at least 20 messages of your own that are not a clear yes, in all four languages, after each kind of question (re-attempt, address, prepaid, return). A question, laughter, an emoji that is not a thumbs up and a message with new details must not confirm.
3. A request to stop is never missed and never invented. Try at least 20 wordings of your own in all four languages, and at least 10 messages that hold the words stop, band, mat or message without asking us to stop.
4. The 300 samples still replay at 300 of 300, and `eval/run_eval.py --pack pack` reports the same accuracy as before this piece.
5. The LLM fill (B1): one call per message at most, only what is missing is taken, an address never goes to the LLM, and a wrong or missing answer changes nothing.
6. Hand back, the STOP repairs and the opener repair (B2, B3, B4): look for a path where a finished conversation gets a new message, where a STOP is lost, or where a customer gets two openers.
7. Dates: the weekday, the digit date and the clock time rules give no wrong day at the edges (Sunday, the last day of a month, 12 am and 12 pm, a pincode or a flat number that looks like a time or a date).
8. No log line holds the conversation id, a name, a phone number, an address, a pincode, a key or message text.
9. The Hindi and Tamil texts that changed are correct and polite. Say plainly when you cannot judge a wording.
10. Only the files that the SPEC allows changed, and the older checks fail on nothing but their line limits.
11. The new unit tests are real tests: each one would fail if its rule was removed. Remove or break three rules of your choice in a copy and see that tests fail.
