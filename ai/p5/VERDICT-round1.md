VERDICT: FAIL

Round 1. There are no earlier verdicts. `python3 ai/p5/check.py` printed `CHECK: PASS`. The unit tests ran 259 tests, all OK.

What I could not do: no browser was used, so findings about layout, frame reloading and referrers come from reading the code. One larger probe script was refused by the permission mode. I ran smaller probes with Flask's test client instead.

## Findings

1. **must fix** - `app/pages.py:27`: the reason code is wrong. The page knows `FUTURE_DELIVERY`, but the TMS sends `FUTURE_DELIVERY_REQUESTED` (270 of the 2000 lines in `pack/ndr_events.jsonl`, and `fixtures/tms_probe.jsonl`). The SPEC says to use the real names and not to guess. I confirmed these effects with the test client:
   - The list shows the raw text `FUTURE_DELIVERY_REQUESTED` instead of "Asked for a later day". The header of the conversation uses the same table.
   - The filter "Asked for a later day" sends `reason_code=FUTURE_DELIVERY` and finds none of these conversations.
   - The test form makes an NDR with a code that no real NDR carries. The sandbox does not refuse it: the probe shows that it accepts even `NOT_A_REASON`.

   Fix the key in `REASONS` and add a test with the real code. `ai/p5/check.py` misses this because all its events are `CUSTOMER_NOT_REACHABLE`. `app/replies.py:247` has the same wrong code (note 14 of `ai/p4/VERDICT-round2.md`), but that file is outside this piece.

2. **should fix** - `app/pages.py:288-297`: the desk message form is shown only in the state `human`, but its address works in every state except opted out. A hand-made POST to an `open` conversation stored the message and answered 303. This also happens without bad intent: one person hands the conversation back while another still has the old page open, and both the desk and the agent then write to the customer. Check the state before sending, and show a line that says why nothing was sent. Keep the existing `note=opted_out` answer.

3. **should fix** - `app/pages.py:269-273`: "Take over" is hidden in the state `human`, but calling its address again adds a second `HUMAN_TAKEOVER` event to the timeline (confirmed). A double click can do the same. Do nothing when the conversation is already with a person.

4. **should fix** - `app/pages.py:19` and `app/pages.py:185-186`: `q` is applied after the newest 1000 conversations were read. An older customer cannot be found by name or AWB, and the page says "No conversation matches these filters." The brand choices (line 215) have the same limit. The numbers above count every conversation, and nothing says that the list was cut. The pack alone has 2000 NDRs, so this size is realistic. Search in SQL, or say on the page that only the newest 1000 are searched.

5. **should fix** - `app/pages.py:101-102` with `app/templates/login.html:10`: when the session ends while the console is open (for example after a logout in another tab), the reloading frame is sent to `/console/login` and shows the login form inside the frame. Logging in there loads the whole console inside its own frame. `target="_top"` on the login form solves it.

6. **should fix** - `app/templates/console_list.html:62`: with no conversations at all and no filter set, the page still says "No conversation matches these filters." The SPEC asks an empty state to say why it is empty, and VERIFY point 9 names "no conversations" and "no match" as separate cases. Give the first one its own sentence.

7. **should fix** - `tests/test_pages.py:133-138`: the SPEC asks for tests of the new numbers. No unit test mentions `new_ndrs`, `contacted_in_30_min` or its percentage. Only `ai/p5/check.py` covers them. There is also no test of an NDR without `attempted_at`, and none that the retry button is shown or hidden.

8. **should fix** - `tests/test_pages.py:119-121`: the scope test is weak. Line 119 looks for a brand and an AWB next to each other in the markup, but the list never shows an AWB, so that line can never fail. Line 121 only looks for `target="_top"`, not for the conversation of the other tenant. Check for that conversation's id in both scopes.

9. **note** - `app/pages.py:99`: a malformed header such as `Origin: http://[` makes `urlsplit` raise. The answer is a JSON 500 instead of 403 (confirmed). The POST is still refused, so this is not a hole.

10. **note** - `app/pages.py:291-294`: the form limits a desk message to 1000 characters, but the server does not. A message of 5000 characters was stored.

11. **note** - `app/pages.py:125-134`: an empty message to an unknown chat id answers 303, not 404. The page it leads to is the 404 page, so the visitor sees the right thing.

12. **note** - `app/templates/conversation.html:4,14` and `app/templates/console_list.html:51`: a customer without a name gives an empty heading and the title " - Ops console" (confirmed). A fallback such as the AWB would help.

13. **note** - `app/pages.py:281-286`: after "Retry the TMS write" fails again, the page looks as before. With a retryable error the agent also records no event, so the desk cannot tell that the retry ran. The SPEC does not ask for a message.

14. **note** - `app/metrics.py:13,38`: an `attempted_at` that is not a date would make `fromisoformat` raise, and then the whole list and the metrics route fail. From reading the code. All TMS samples I saw hold valid times, and a missing value is handled.

15. **note** - `app/main.py:56-61`: `MESSAGE_FEE_INR` accepts `nan`, `inf` and negative numbers, which would show a meaningless cost.

16. **note** - `app/templates/console.html:37`: without a demo key every tenant is shown, as the SPEC asks, but the Scope box still says "Demo tenant".

17. **note** - `app/static/app.css:124-125`: the pieces for "Opted out" and "Closed for abuse" are hard to see. "Opted out" has a contrast of 1.6 to 1 on the page and 1.3 to 1 next to its neighbour. The legend gives the counts in text, so nothing is lost.

18. **note** - `app/pages.py:259-260`: one blank line instead of two before `_back`. The file is at exactly 330 lines, so a fix for the findings above has to save lines elsewhere.

19. **note** - `app/web.py:75-76`: the JSON body check now covers only `/api/` and `/internal/`. The SPEC does not list this change, but the HTML forms cannot work without it, and the API is guarded as before.

20. **note** - `app/templates/login.html:2-4`, `console.html:3`, `conversation.html:3`: a meta tag relaxes the referrer rule to `same-origin` on these pages. The reason is sound: under `no-referrer` a browser posts `Origin: null`, which the guard refuses. Other sites still get no referrer, and the header is sent as the SPEC asks.

## The points of VERIFY.md

1. Field names: every field that a template shows exists. The reason code is wrong (finding 1).
2. Markup: good. Quotes and angle brackets in a name, brand, AWB, `q` and `note` came out escaped. Nothing is marked safe.
3. The guard: good. Every `/console` route except the login answered 302 without a session, also with a slash at the end. Every POST answered 403 with a foreign `Origin`.
4. Frames: the addresses, the queries and the newest mark are right, and the forms sit outside the frames. Not tried in a browser. See finding 5.
5. Buttons: the right ones are shown for each state. Hand back and retry do nothing when they do not apply. Findings 2 and 3 are the exceptions.
6. Numbers: they follow the SPEC, also with no conversations, nothing rescued and no `attempted_at`. The tenant filter covers every query, and no other tenant leaks into the demo scope.
7. The look: follows the SPEC, judged from the CSS. The lowest text contrast I worked out is 6.07 to 1 (coral on the raised panel).
8. Accessibility: controls have labels, frames have titles, focus is visible, and pages have a language and a title.
9. Empty and error states: good except finding 6.
10. The chat link: the header is set, nothing loads from another site, and the id is in no log line of the app.
11. Readability: good, plain Python and HTML. The changes in older files stay within the SPEC, apart from the needed one in finding 19. The unit tests are real, with the gaps in findings 7 and 8.
