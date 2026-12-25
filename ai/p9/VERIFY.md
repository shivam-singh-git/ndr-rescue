# Points for the verifier of piece P9

The checks cannot judge these. Judge each one by reading the code and by trying things against `tests/fake_tms.py`.

1. Section A is now the one rule of Amendment 3. Find a message that has a cancel word and a "no" word of the list outside the refusal phrases, and that is still read as a return without a conflict. That would be a must fix. A keep-order wording that has no "no" word of the list is a note. A plain return that is now "unsure" is a note too: the rule accepts that on purpose, because unsure writes nothing. Say also whether a reader can follow `keeps_order` without knowing regular expressions.
2. Section B: look for a state or an order of events in which a return is still written after the customer's keep-order message: a failed write and the retry button, a take over and a hand back, a crash between the yes and the write (`tick` replays), an opt-out.
3. Section C: no character outside the closed list lets a yes through, with and without an LLM answer. Hindi and Tamil yes-words still work, also with their vowel signs.
4. Section D: remove `.start()` in a copy and see that a unit test fails.
5. The 300 samples still replay at 300 of 300.
6. Only the files that the SPEC allows changed, and the older checks fail on nothing but their line limits.
7. The new unit tests are real tests: break three rules of your choice in a copy and see that tests fail.
