# Points for the verifier of piece P7

The checks cannot judge these. Judge each one by reading the code and by trying things against `tests/fake_tms.py`.

1. Nothing is written to the TMS unless the customer's yes answers a confirmation question that is still open (B4). Look for any path where `confirm_open` stays true although another text was sent, or where a write happens with the flag false. Try the hint, the redirect, the no-promise text, a new proposal, a take over and a hand back, and a restart of the process between the question and the yes.
2. The yes and no rules are now closed lists plus the word rule (B3). Judge whether the code does what B3 says. One more odd wording that B3 itself lets through is a note for the next piece, not a must fix and not a should fix: an unclear answer now gets the question again and writes nothing, which is the safety net.
3. "Do not cancel" never leads to a return (B1), in all four languages for the phrases the code knows.
4. The database retry (A): the lock is held across the reopen, a second failure is raised, an error that is not about the connection is not retried, and the URL or password is in no log line or exception text that the code builds. Say whether the docstring is honest about the statement that may run twice.
5. The 300 samples still replay at 300 of 300, and `eval/run_eval.py --pack pack` reports the same accuracy as before this piece.
6. The pilot brand filter (C) cannot make the poller loop or skip an NDR of a pilot brand, and the cursor moves as before.
7. The page fixes (D) escape the AWB like every other value.
8. Only the files that the SPEC allows changed, rules that B3 replaces are really gone, and the older checks fail on nothing but their line limits.
9. The new unit tests are real tests: break three rules of your choice in a copy and see that tests fail.
