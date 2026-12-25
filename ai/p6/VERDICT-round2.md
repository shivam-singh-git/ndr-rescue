VERDICT: FAIL

What was run:

- `python3 ai/p6/check.py`: `CHECK: PASS`.
- `python3 -m unittest discover -s tests -t .`: 232 tests, OK.
- `ai/p1/check.py` and `ai/p4/check.py`: PASS.
- `ai/p2/check.py` and `ai/p3/check.py`: fail only on their old line limits (P3 also repeats the P2 result).
- `eval/run_eval.py --pack pack`: overall 100.0%, 300 of 300.

What was not run: this session was not allowed to execute my own Python probes. I therefore tried no messages of my own against `tests/fake_tms.py` and broke no rules in a copy. The new findings below are **traced by hand** through the code, not reproduced. Each one names its message, so it can be confirmed with one call of `understand(...)`. The real TMS, a real LLM and PostgreSQL were not tried either.

## Findings

1. **must fix** - `app/understand.py:232` and `app/understand.py:235-251`: a STOP is missed when a comma stands between "stop" and the messaging word (traced). This came in with the round 1 repair.
   - `Too many messages, stop`, `Stop, no messages`, `messages, please stop`, `stop, you keep messaging me` and `बहुत मैसेज आ रहे हैं, बंद करो` are not an `opt_out`. They end as `unclear`, so the customer who said STOP gets the redirect message, the TMS is not told and reminders go on.
   - Cause: `_is_opt_out` splits the message at commas and `_refuses_messages` looks at each part alone. One part has "stop", the other has the noun, and neither matches.
   - It breaks A3 rule 2 ("it has `stop` or `band` or `बंद`, and a messaging word") and A3 rule 3, which says "anywhere in the message" for Hindi and Tamil.
   - It is a regression: `_is_opt_out` at commit 0617c94 looked at the whole message, so the four English messages were an `opt_out` there.
   - An LLM may catch some of these. It is not there without a key, and it is never asked in an `ADDRESS_ISSUE` conversation.
   - Fix: apply the `stop` / `band` / `बंद` rule to the whole message, after `NOT_A_STOP` was taken out. Keep the split at commas only for the negations (`mat`, `मत`, `வேண்டாம்`), which is where round 1 needed it. Add the messages above as tests. Do it together with finding 2, or phrases such as `phone band ho gaya, message karo` become an invented STOP.

2. **should fix** - `app/understand.py:52`, `app/understand.py:239`, `app/understand.py:248`: a STOP is still invented for "band" in the sense of "switched off" or "closed" (traced).
   - `NOT_A_STOP` covers `band` and `बंद` only directly before `tha`, `thi`, `hai`. The usual `band ho gaya` is not covered: `phone band ho gaya tha message kar dena`, `phone band ho gaya tha isliye message nahi dekha`, `फोन बंद हो गया था मैसेज करना`, `dukaan band rahegi kal message karna`. Without a comma all four are an `opt_out`.
   - These are natural answers to "we could not reach you". The customer is silenced for good, also for later NDRs of that phone, and the TMS is told.
   - The code follows the letter of A3.2. Suggested: also take out `band` / `बंद` followed by `ho`, `hो`, `हो`, `rahega`, `rahegi`, `rehta`, `rehti`, `रहेगा`, `रहेगी` (not `kar`, `karo`, `करो`).

3. **should fix** - `app/understand.py:55`, `app/understand.py:71-75`: some plain refusals of messages are still read as a return (traced).
   - `I don't want your messages`, `I don't want to receive messages`, `I do not want to get these messages`: the pattern allows only `me`, `us`, `any` and `more` between the verb and the noun, so the RTO phrase `don't want` wins and we ask whether to return the order. `conflict` is false, so the LLM is not asked. A "yes" to that question would send the order back.
   - Read as `unclear`: `do not send any further messages`, `stop bhai`, `stop sir`, `yes stop`.
   - Suggested: allow a few more words (`your`, `these`, `to receive`, `to get`, `further`) and add `bhai`, `sir`, `yes` to the stop fillers.

4. **note** - `app/understand.py:55`, `app/understand.py:239`: rarer invented STOPs (traced): `don't send message before 6 pm`, `stop at the gate and message me`, `call mat message karo` without a comma. The last two follow the letter of A3.

5. **note** - `app/understand.py:259-263`: only a leading "is" marks a question without its mark. `ok is it done`, `all ok is it` and `ok ha ha` are still a yes (traced). The code follows A2, and such messages are rare.

6. **note** - `tests/`: two items still have no unit test that would fail without them: the length of the conversation id (B4) and the `time_parts` condition for an LLM yes (E3.4, `app/agent.py:80`). Round 1 found that both survive when broken, and no test of the diff covers them. `check.py` covers the id.

7. **note** - `app/pii.py:55-59`: the phone hash changed, but opt-outs stored by an earlier version keep the old hash. After an upgrade of an existing database, a customer who said STOP before gets the opener of the next NDR. `app/db.py:226` does care for old databases. Start with a fresh database, or say so in the deployment notes.

8. **note** - `app/agent.py:459`: the Idempotency-Key sent to the TMS starts with the conversation id, which B6 calls the secret of the chat link. The logs are clean, but the TMS gets it. A hash of the id would do as well, but changing it now would break keys that are already in use.

9. **note** - `app/agent.py:518-537`: `_carry_out_again` mixes a bare `return` with `return None` and `return error`. It works, but three explicit returns would be easier to explain.

10. **note** - `app/agent.py:683-693`: open from round 1 (its finding 8). When a STOP raises before the state is saved, `fail_safe` still sends the hand-off text. The next `tick` silences the conversation and tells the TMS, so the STOP is not lost.

11. **note** - `app/understand.py:120-125`: open from round 1 (its finding 9). `24/7`, `5-10 minutes late` and `Rs 12.5 only` still give a day. The result is a proposal that needs a yes.

12. **note** - the working tree also has changes in `ai/p4/run.log`, `ai/p5/` and `ai/p6/`. Git cannot tell who made them.

## The round 1 findings

- 1 (must fix, the desk writes after a STOP): **resolved**. `send_as_human` also refuses in state `opted_out` (`app/agent.py:700`), with a test for an `NDRS` item and one without a phone.
- 2 (question without a mark): **resolved** for all listed messages, also for a yes of the LLM through `may_confirm`. See finding 5 for the rest.
- 3 (invented STOP): **resolved** for the listed messages, all of which are in a passing test. The repair caused finding 1, and finding 2 is a close variant that is still open.
- 4 (missed STOP): **resolved** for the listed wordings, all of which are in a passing test. See finding 3 for others.
- 5 (a refused repeat leaves the customer stuck): **resolved**. `tick` hands the conversation to the desk (`_give_up`), with a test.
- 6 (small talk after the crash blocks the write): **resolved**. Only a new proposal stops it (`db.asked_again`). A "no" withdraws the write, and `retry_write` respects that too. All three have a test.
- 7 (missing unit tests for D5 and E7): **resolved**. `MainTest` in `tests/test_web.py` covers the stripping and `COOKIE_SECURE`, and `tests/test_agent.py` covers the stored `attempted_at`.

## The points of VERIFY.md

1. Readable: mostly. `_intent` shows the order of the rules in one place. The STOP rules are now the hardest part to explain: whole phrases, a removal pattern, a split at commas, four regular expressions and three language rules.
2. Nothing written without a clear yes: holds by reading. Every write goes through `_execute` after a `yes`, or repeats one that was confirmed. I could not run the 20 messages. See finding 5.
3. STOP never missed and never invented: does not hold, see findings 1 to 4.
4. Samples: 300 of 300, and the eval reports 100.0%.
5. LLM fill: holds by reading and by the checks. There is one call site per message, only missing parts are taken, address messages and `ADDRESS_ISSUE` conversations return before the call, and a failed or different answer keeps what the rules found.
6. Hand back, STOP and opener repairs: by reading, no second opener (start lock, conversation lock and the check for any message) and no reminder after a finished conversation. A STOP is lost only through findings 1 and 3.
7. Dates: 12 am, 12 pm, 11:59, 16:59 and 17:00 are covered by passing tests. Sunday and the end of a month go through `dates.bookable_day` and `next_day_of_month`, which read correctly. See finding 11 for the exceptions.
8. Logs: every log call in `app/` was read. None holds the id, a name, a phone, an address, a pincode, a key or message text. The filter on the `tms` logger hides the pincode in the path.
9. Texts: `पास का लैंडमार्क`, `पास का कोई लैंडमार्क` and the new Hindi, Hinglish and English `date_alternative` read as correct and polite. The Tamil texts follow the SPEC and look polite, but I cannot judge like a native speaker whether `மிக அருகிலுள்ள நாள்` sounds natural for a date.
10. Files: outside `ai/`, only allowed files changed. The older checks fail on their line limits only.
11. Unit tests: they assert real behaviour by reading. I could not break rules in a copy this time. See finding 6.
