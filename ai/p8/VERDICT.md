VERDICT: PASS

No finding is a must fix. Four are should fix. No path was found where the service, without a click by the desk or a wrong answer of the LLM, writes a return that the customer had refused in words the lists know.

What was run:

- `python3 ai/p8/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: passes, 305 tests.
- `ai/p2/check.py`: 300 of 300. It fails only on two old line limits (`db.py`, `agent.py`). `ai/p4/check.py`: PASS. `ai/p6/check.py`: fails only on four old line limits. `ai/p7/check.py` was run by the P8 check, which found nothing but line limits.
- My own probes against `tests/fake_tms.py`, and 11 broken rules plus a control run, in copies outside the repo.

"Reproduced" means that a probe showed it. The real TMS, a real LLM, PostgreSQL, gunicorn and a browser were not tried. There are no earlier verdicts for P8.

## Findings

1. **should fix** - `app/understand.py:132`, `app/understand.py:134`, `app/understand.py:155-160`: a plain request to cancel is now read as "do not cancel" (reproduced, and new in this piece).
   - Phrases are matched after punctuation is dropped. So `Cancel. Nahi chahiye` ("Cancel. I do not want it") holds `cancel nahi`. The same happens with `cancel, nahi chahiye mujhe`, `please cancel, nahi lena`, `रद्द, नहीं चाहिए` and `I will not. Cancel it`. With the old list all five are `rto` without a conflict; now they are `unclear` with one.
   - Without an LLM, three such messages in a row get two redirects and then the handoff to the desk. The customer never gets the cancel question.
   - When the cancel question is open, the message drops the return and the customer reads "tell us what you would like instead". B1 makes this so whatever the LLM says.
   - Why not a must fix: the SPEC asks for these phrases, and nothing wrong is written.
   - Suggested: do not match a keep-order phrase across `.`, `,`, `!` or `।`, and do not count `cancel nahi chahiye`. Add these messages as tests.

2. **should fix** - `app/agent.py:262-266`: B1 works only in the state `awaiting_confirmation`, but the SPEC says "when the pending action is a return", without a state.
   - After a failed write (reproduced): `Cancel it`, `yes`, the TMS answers 500, so the state is `needs_human` and the return stays pending with its key. The customer writes `do not cancel`. The agent is silent and changes nothing. The desk presses "Retry the TMS write", and the TMS has `RTO_CONFIRMED`. `tick` alone does not write it.
   - After a price question (reproduced): `Cancel it`, `give me a discount`, `do not cancel`. The state is `open`, so the customer gets the redirect and not `ask_again`, and the return stays pending. A yes after it writes nothing, so this half is harmless.
   - Why not a must fix: the first path needs a person who presses the button with the customer's message on the same page. A plain `no` has the same gap, and it is older than this piece.
   - Suggested: when the pending action is `rto` and the message says to keep the order, withdraw the write and drop the return in every state except the opted-out one. The agent can stay silent where it is silent now.

3. **should fix** - `app/understand.py:199-202`, `app/understand.py:257-260`: some emoji outside the list of eight still let a yes through when the LLM says yes.
   - `_bars_a_yes` looks only at the Unicode categories So and Sk. The emoji ⁉️ and ‼️ (Po), ↔️ (Sm), ◽ (Sm) and keycaps such as #️⃣ (Me) are in other categories.
   - The rules alone are safe: `ok ⁉️` is `unclear`. But `may_confirm("ok ⁉️")` is true, so one wrong `yes` of the LLM confirms. Reproduced with a fake LLM: `Cancel it`, `ok ⁉️`, and the return is written. ⁉️ is a question, the same case as `ok ❓`.
   - Suggested: refuse these characters in `_bars_a_yes` too, and add `ok ⁉️` to `test_only_a_few_emoji_may_stand_in_a_yes`.

4. **should fix** - `tests/test_web.py:268-292`, `app/web.py:311`: no test notices when `create_app` builds the clock but does not start it.
   - With `.start()` removed, all 305 unit tests pass (tried). From reading it, `ai/p8/check.py` does not notice either: it looks at `seconds` and calls `run_once` itself.
   - The code is right today: a probe saw the threads. But this is the one line that the piece exists for, and without it the service would send no reminder and log nothing.
   - Suggested: assert that a living thread named `ndr-clock` exists after `create_app`.

5. **note** - `app/agent.py:260-261`: "whatever the LLM says" has one exception. When the LLM answers `opt_out` to `do not cancel`, the customer is opted out and does not get `ask_again` (reproduced). The return is dropped, so nothing is written.

6. **note** - `app/agent.py:265-266`: `do not cancel, come tomorrow evening` as the answer to the cancel question gets `ask_again`, and the day and slot are lost (reproduced). The SPEC asks for exactly this. Going on with the re-attempt would save the customer a message.

7. **note** - `app/agent.py:266`, `app/agent.py:366`: the message is turned into a `no`, and a `no` never switches the language. So a Tamil `ரத்து செய்ய வேண்டாம்` in an English conversation is answered in English (reproduced). That rule is meant for short words such as "ok", not for a whole sentence.

8. **note** - `app/understand.py:130-134`: wordings that the lists miss. By VERIFY point 3 this is a note.
   - Read as `rto`: `cancel nhi karna`, `cancel mt karo`, `ரத்து பண்ணாதீங்க`, `ரத்து செய்யக்கூடாது`, `ரத்து செய்யவேண்டாம்` (one word) and a backtick in ``don`t cancel``.
   - `unclear` without a conflict: `कैंसिल नहीं करना`, `कैंसिल न करें`.
   - The customer gets the question again. After `cancel nhi karna`, an `ok` to it writes the return (reproduced). `nhi` is a common spelling and worth adding.

9. **note** - `app/agent.py:87-90`: when nothing is pending and the LLM answers `rto` to `do not cancel`, the customer gets the cancel question, and a yes to it writes the return (reproduced with a fake LLM). It is the behaviour that P7 accepted: the question is clear and needs its own yes.

10. **note** - `app/clock.py:3-4`, `.env.example:17-18`: the docs say that the service must run with one worker process, but not what goes wrong otherwise. See VERIFY point 1 below. Two more limits are not mentioned: a host that puts an idle service to sleep also stops the clock, and with `gunicorn --preload` the thread would start in the parent process and not in the worker. The Dockerfile uses one worker and no preload. From general knowledge, not tried.

11. **note** - `app/understand.py:193-196`: `👍 😊` is not a yes, although both emoji are allowed (reproduced). The SPEC says "only when", so this is allowed, and the customer is only asked again.

12. **note** - `tests/test_clock.py:53`, `tests/test_clock.py:64`: the two inner `sleep` functions have no docstring. The rule says every function.

13. **note** - the working tree has one new line in `ai/p7/run.log`, about the commit of P7. Git cannot tell who made it. The time and the wording fit the script that runs the pieces.

## The requirements of the SPEC

- **A, the clock**: met. Names, defaults, return values, the order sleep then turn, the daemon thread and the docstring are as asked. A sleep that raises is caught and waits one second, so the loop does not spin.
- **A, the wiring**: met. The routes and the clock call the same two functions, and `poll` is `None` without a demo key. `CLOCK_SECONDS=0` is refused at the start, which the SPEC did not ask for but is sensible.
- **B1**: met while the question is waiting. See finding 2 for the other states, and findings 5 to 7.
- **B2**: met. All eleven phrases are there. Finding 1 is their side effect.
- **B3**: met. After a desk text, all four kinds of question are asked again, and only the next yes writes.
- **B4**: met for the rules. The gap is in the way through the LLM, finding 3.
- **Rules**: line limits, function length, imports and the absence of `async` are fine. Docstrings: finding 12.
- **Tests**: 16 new test methods, at least one for each item.

## The points of VERIFY.md

1. The clock cannot die from an ordinary exception, and the log line holds only the name of the call and the type of the error.
   - `create_app` called twice with the clock on starts two threads, one per app. After `stop`, a sleeping thread takes no further turn (tried), so it touches no database. The tests stop every clock that they start. `Database` has no close method, so nothing closes the database under a thread.
   - Two gunicorn workers: from reading the code, each has its own clock, its own locks and its own poll cursor. In a short window both can send the same reminder, or one of them fails on the primary key of `messages`. TMS writes keep their Idempotency-Key. In one simulated order of the two ticks, with two agents on one SQLite file, only one reminder was sent. The docs are honest that one worker is required, but do not give the reason (finding 10).
2. Clock and requests: `tick` and `poll` take the same locks from both sides. With 60 NDRs, two clocks and three threads on the routes at the same time there were 60 conversations with one opener each, then one reminder each, and no failed turn. The shared cursor is a plain dict. Two polls at once can move it back a page, which only reads that page again.
3. B1 and B3: the paths that are left are findings 2, 3, 8 and 9.
4. B4: finding 3. The other intents ignore emoji as before: `please stop 🚫`, `STOP ❌` and `stop 🤔` are `opt_out`, `cancel it 😡` is `rto`, `tomorrow evening 🤔` is `reattempt`.
5. Samples: 300 of 300.
6. Files: only allowed files changed, apart from finding 13. The older checks fail on line limits only.
7. Unit tests: real. 10 of 11 broken rules made at least one test fail, among them B1, B2 (Tamil), B3 and both halves of B4. The one that survived is finding 4.

## The findings that this piece had to resolve

- `ai/p7/VERDICT.md` 1: resolved while the question is waiting. The rest is finding 2.
- `ai/p7/VERDICT.md` 2: resolved.
- `ai/p7/VERDICT.md` 3: resolved for every wording that it names.
- `ai/p7/VERDICT.md` 11: resolved for `ok ❓` and `ok 🚫`. The rest is finding 3.
