# SPEC P9: four gaps that the verifier of P8 found

Read findings 1 to 4 of `ai/p8/VERDICT.md` first. Finding 1 is a step back that P8 itself made: a plain "Cancel. Nahi chahiye" is no longer understood as a return.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Files

Changed, only as described below: `app/understand.py`, `app/agent.py`, and the test files `tests/test_understand.py`, `tests/test_agent.py`, `tests/test_web.py`.

Do not touch anything else, and nothing inside `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15, the standard library and `flask` only. No `async`. Every function at most 40 lines, every class and function with a docstring.
- Line limits: `agent.py` 800, `understand.py` 475. The checks of earlier pieces may report their older, lower limits; that is the only failure they may report.
- `python3 ai/p2/check.py` replays the 300 samples. It must stay at 300 of 300.
- You are done only when `python3 ai/p9/check.py` prints `CHECK: PASS`. If `ai/p9/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## A. "Do not cancel" is read inside one clause only (`app/understand.py`)

1. A keep-order phrase counts only when all of it stands inside one clause. A clause ends at `.`, `,`, `!`, `?`, `;`, `:`, `।` or a line break. So these five are a return (`rto`) with `conflict` false, as they were before P8: `Cancel. Nahi chahiye`, `cancel, nahi chahiye mujhe`, `please cancel, nahi lena`, `रद्द, नहीं चाहिए`, `I will not. Cancel it`.
2. The four short phrases `cancel nahi`, `cancel na`, `रद्द न`, `रद्द नहीं` count only when the next word of the clause starts with `kar` (`कर` in Hindi script), or when they end the clause. So `cancel nahi karna`, `cancel na karo`, `रद्द न करें`, `रद्द नहीं करना` and `order cancel nahi` still mean "keep the order" (never `rto`, `conflict` true), and `cancel nahi chahiye` is a return again (`rto`, `conflict` false). A return is safe to propose, because nothing is written before the customer says yes to the cancel question.
3. All other keep-order phrases of P7 and P8 stay as they are, inside one clause.

## B. "Do not cancel" drops a waiting return in every state (`app/agent.py`)

P8 drops the return only in the state `awaiting_confirmation`. Now: when the pending action is a return and the customer's message is a keep-order message, the return is dropped in every state except `opted_out`.

1. In the states where the agent speaks, the customer gets `ask_again`, as in P8.
2. In the states where the desk is in charge (`human`, `needs_human`), the agent stays silent. The timeline gets an event `RETURN_WITHDRAWN`.
3. A write that failed and waits for the desk is withdrawn too: after the message, "Retry the TMS write" (`retry_write`) must not write the return. It answers the way it answers today when there is nothing to retry.
4. `Yes, correct` after the message writes nothing in any state.

## C. Only letters, plain punctuation and the eight emoji may stand in a yes (`app/understand.py`)

P8 looked at two Unicode categories only. Now the rule is a closed list, and it holds for the rules and for `may_confirm`:

- A message can be a `yes`, and `may_confirm` can be true, only when every character outside ASCII is a letter, a combining mark of a script, a digit, a space, one of `।` `॥` `’` `‘` `“` `”` `…`, or part of one of the eight emoji of P8 (the emoji itself, a skin tone, the variation selector U+FE0F, the joiner U+200D).
- So `ok ⁉️`, `ok ‼️`, `ok ↔️`, `ok #️⃣` and `ok ◽` are not a `yes`, and `may_confirm` is false for them. A keycap mark (U+20E3) is not a combining mark of a script.
- These stay a `yes`: `Yes, correct…`, `ठीक है।`, `ok…`, `haan 👍🏽`, `“yes”`, `ok.`, `ஆம், சரி`.

## D. A test that the clock really runs (`tests/test_web.py`)

Add a test that fails when `create_app` builds the clock but does not start it: after `create_app` with `internal_clock` on, a living thread named `ndr-clock` exists. Stop the clock at the end of the test.

## Tests

At least 10 new test methods: the five messages of A1, the short phrases of A2, the states of B (one test per state group, with a failed write for B3), the characters of C, and D.

## Amendment 1 (after the verdict of round 1)

The verifier showed that point A2 was too narrow. It read polite, past and other forms of "do not cancel" as a plain return: `cancel na kijiye`, `maine cancel nahi kiya`, `cancel nahi hona chahiye`, `cancel nahi krna`, `रद्द न कीजिए`. A short "ok" after the cancel question would then write a return that the customer had refused. This amendment replaces point A2 and adds two points.

**A2 (new).** The rule is turned around. The short phrases `cancel nahi`, `cancel na`, `रद्द न`, `रद्द नहीं` keep the order (never `rto`, `conflict` true) whatever follows them in the clause. The second word may also be spelled `nahin`, `nhi`, `naa` or `ना`. There is one exception: when the next word of the clause is `chahiye`, `chahie`, `chaiye`, `lena`, `चाहिए` or `लेना`, the phrase does not count and the message is read as before P8. So `cancel nahi chahiye` and `cancel nahi lena` are a return (`rto`, `conflict` false), and `cancel nahi hona chahiye` keeps the order, because its next word is `hona`. An unknown next word falls on the side that writes nothing.

**B5.** Dropping the return and changing the state happen in one database statement, as in P8 (finding 2 of the verdict). A crash between two statements must not leave a row that says `awaiting_confirmation` with nothing pending.

**Tests.** Add the messages of finding 1 as unit tests, and one test that fails when the failed write is not withdrawn (note 9 of the verdict).

## Amendment 2 (after the verdict of round 3)

The verifier showed two more steps back. Both read a "do not cancel" as a plain return. This amendment replaces point A1, widens A2 and adds one phrase group. Where it differs from the text above, this amendment wins.

**A1 (new).** There are two kinds of keep-order phrases.

- Phrases that start with the cancel word (`cancel nahi`, `cancel na`, `cancel mat`, `रद्द न`, `रद्द नहीं`, `रद्द मत`, `कैंसिल मत`, `कैंसल मत` and their other spellings) also count when a clause end stands between the cancel word and the "no" word. So `Cancel? Nahi karna`, `Cancel? Nahi`, `cancel, mat karo`, `Cancel. Mat karo`, `order cancel, nahi karna`, `रद्द, मत करो` and `रद्द, नहीं करना` keep the order (never `rto`, `conflict` true). The "want or take" exception of A2 still holds across the clause end, so the five messages of the old A1 that have such a word stay a return: `Cancel. Nahi chahiye`, `cancel, nahi chahiye mujhe`, `please cancel, nahi lena`, `रद्द, नहीं चाहिए`.
- Phrases that start with the "no" word (`not cancel`, `do not cancel`, `never cancel`, `mat cancel` and the like) count only inside one clause. So `I will not. Cancel it` stays a return.

**A2 (wider).** After the cancel word, the "no" word may be spelled in any common way: in Latin letters `na`, `naa`, `nahi`, `nahin`, `nhi`, `nahee`; in Hindi script any word that starts with `न` and is a form of "no" (`न`, `ना`, `नही`, `नहीं`, `नहीँ`, `नहि`, `नहिं`, `नाही`). The "want or take" words are `chahiye`, `chahie`, `chaiye`, `lena`, `leni`, `lene`, `चाहिए`, `चाहिये`, `लेना`, `लेनी`, `लेने`.

**A4.** `I do not want to cancel`, `I don't want to cancel` and `dont want to cancel` keep the order (finding 3 of the verdict).

**Tests.** Add the messages of findings 1, 2 and 3 as unit tests. Rename the test whose name still describes the old A2 rule (note 11).

## Amendment 3 (after the verdict of round 6): one simple rule replaces section A

Four rounds showed that pairing a cancel word with a "no" word by position cannot be made right. Every exception opened a new gap (`Cancel? Nahi bhejo`), and the code became hard to explain. This amendment replaces section A and the A points of Amendments 1 and 2 for messages in Latin and Hindi script. Sections B, C and D stay as they are. Where this amendment differs from the text above, it wins.

**The rule.** A message may say "do not cancel" (`keeps_order` is true, the intent is never `rto`, `conflict` is true) when both hold:

1. One of its words starts with a cancel word: `cancel`, `रद्द`, `कैंसिल`, `कैंसल`.
2. After the refusal phrases below are taken out of the message, a "no" word is left anywhere in it.

Word order, distance and punctuation play no part. An unknown wording therefore falls on the side that writes nothing: the LLM is asked, or the customer is asked again.

**"No" words.** `no`, `not`, `never`, `dont`, `don't`, `didnt`, `didn't`, `wont`, `won't`, `cant`, `can't`, `cannot`, `nahi`, `nahin`, `nahee`, `naheen`, `nhi`, `nai`, `na`, `naa`, `mat`, `matt`, `nako`, `मत`, `नको`, `न`, `ना`, `नाही`, and every word in Hindi script that starts with `नह`.

**Refusal phrases.** They say "I do not want the order", so their "no" does not count: `never ordered`, `not ordered`, `did not order`, `didn't order`, `didnt order`, `order hi nahi kiya`, `order nahi kiya`, `order nhi kiya`, `nahi chahiye`, `nahi chahie`, `nahi chaiye`, `nhi chahiye`, `nahin chahiye`, `nahi lena`, `nahi leni`, `nahi lene`, `nhi lena`, `don't want it`, `dont want it`, `do not want it`, `don't want this`, `dont want this`, `do not want this`, `not interested`, `नहीं चाहिए`, `नहीं चाहिये`, `नही चाहिए`, `नहीं लेना`, `नहीं लेनी`, `नहीं लेने`, `ऑर्डर नहीं किया`, `आर्डर नहीं किया`. A phrase is taken out only as whole words.

**Tamil** stays as it is today: a message that holds `ரத்து செய்ய வேண்டாம்`, `ரத்து செய்யாத`, `ரத்து வேண்டாம்`, `ரத்து பண்ண வேண்டாம்` or `ரத்து பண்ணாத` keeps the order.

**What follows from the rule**

- These keep the order: `do not cancel`, `cancel mat karo`, `cancel na kijiye`, `maine cancel nahi kiya`, `cancel nahi hona chahiye`, `Cancel? Nahi karna`, `cancel, mat karo`, `Cancel? Nahi bhejo`, `कैंसिल नहीं करना`, `cancel नहीं करना`, `रद्द nahi karna`, `रद्द नहीँ करना`, `I do not want to cancel`, `no need to cancel`, `I didn't cancel`.
- These are a return without a conflict, as before P8: `Cancel. Nahi chahiye`, `cancel, nahi chahiye mujhe`, `please cancel, nahi lena`, `रद्द, नहीं चाहिए`, `cancel nahi chahiye`, `cancel nahi lena`, `I never ordered this. Cancel it.`, `Maine order hi nahi kiya. Cancel karo`.
- `I will not. Cancel it` is no longer a plain return, because its "no" stands outside a refusal phrase. This is accepted on purpose.

**Code shape.** Three tuples of words and one function `keeps_order` of at most 15 lines, which a reader can follow without knowing regular expressions. Remove `CANCEL_WORD`, `NOT_ABOUT_PARCEL`, `NO_WORD`, `WANT_OR_TAKE`, `CANCEL_THEN_NO` and the old phrase list. Undo the squeezing of lines that was done to fit the line limit (notes 6 and 7 of the verdict). The limit of `understand.py` is now 480 lines.

**Tests.** One unit test per group above. Change or remove the older tests that state the opposite.
