# Points for the verifier of piece P10

The checks cannot judge these. Judge each one by reading the code and by trying things against `tests/fake_tms.py`.

1. The sieve never leaves out a due conversation: think about timestamps with and without fractions of a second, about the moment exactly at the limit, and about a reminder time and a hand-over time that differ. Timestamps are compared as text in SQL; say whether that is safe for the form in which the agent stores them.
2. The statement is right on PostgreSQL too (read it; `app/db.py` turns `?` into `%s`).
3. Reminders, hand-overs and the counts are the same as before this piece for the same history. Try a history of your own with both versions (`git stash` is not allowed; copy the old `tick` into a scratch file).
4. Section B: no message with a cancel word and "don't want", "dont want" or "do not want" is a return without a conflict. A plain return that is now "unsure" is a note, as in P9. Section C: `_parse_address` gives the same parts as before for ten addresses of your choice (compare with the committed file).
5. The 300 samples still replay at 300 of 300.
6. Only the files that the SPEC allows changed, and the older checks fail on nothing but their line limits.
7. The new unit tests are real tests: break two rules of your choice in a copy and see that tests fail.
