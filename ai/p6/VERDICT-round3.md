VERDICT: FAIL

Written by the orchestrator after round 3. The verifier of round 2 is in `VERDICT-round2.md`; its findings 1 to 3 are all about wordings of a request to stop, and each repair opened a new gap.

1. **must fix** - The SPEC has a new section F at its end. It replaces rules 2 and 3 of A3 and their word lists with three groups: a certain `opt_out` (F1), the new intent `stop_maybe` (F2) and neither. Build section F exactly as written, remove the older stop rules it replaces (also the comma splitting and the `NOT_A_STOP` list of the last rounds), and add the text `stop_hint` in four languages. `python3 ai/p6/check.py` has new lines for it.

2. **should fix** - Findings 4 to 9 of `VERDICT-round2.md` that are not about stop wordings: fix the ones marked should fix, if round 3 did not already.

3. **should fix** - Each new rule of section F gets a unit test.
