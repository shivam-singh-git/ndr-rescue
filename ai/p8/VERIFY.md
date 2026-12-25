# Points for the verifier of piece P8

The checks cannot judge these. Judge each one by reading the code and by trying things against `tests/fake_tms.py`.

1. The clock cannot die and cannot run twice: an exception in a tick or a poll is swallowed and logged without message text, names or keys, and `create_app` called twice with the clock on (as tests do) leaves no thread that touches a closed database. Say what happens with two gunicorn workers, and whether the docs in the code are honest about it.
2. The clock and a request never corrupt each other: `run_tick` and `run_poll` use the same locks as the routes, and the poll cursor is shared safely.
3. B1 and B3 close their paths completely: look for another way in which a return is still written after the customer said "do not cancel", or after a text that was not the confirmation question. One more odd wording of "do not cancel" that the lists miss is a note, not a should fix: the customer then gets the question again and must still say yes.
4. B4: no emoji outside the list of eight lets a yes through, and the opt-out and other intents still ignore emoji as before.
5. The 300 samples still replay at 300 of 300.
6. Only the files that the SPEC allows changed, and the older checks fail on nothing but their line limits.
7. The new unit tests are real tests: break three rules of your choice in a copy and see that tests fail.
