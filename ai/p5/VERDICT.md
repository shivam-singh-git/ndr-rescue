VERDICT: PASS

Round 2. `python3 ai/p5/check.py` printed `CHECK: PASS`. The unit tests ran 267 tests, all OK. I also ran my own probe script with Flask's test client (outside the repo): the guard on every route, injection, odd input, the buttons in all seven states, every button address called by hand, the numbers, and a list of 2000 conversations.

What I could not do: no browser was used. Layout, the reloading of the frames, the scroll position and the `Origin` that a real browser sends are judged from the code only.

## Findings of round 1

All must fix and should fix findings are resolved.

1. Reason code (must fix): resolved. `app/pages.py:26` has `FUTURE_DELIVERY_REQUESTED`, the code in the pack and in the TMS probe. Tested at `tests/test_pages.py:127`.
2. Desk message outside `human`: resolved. Called by hand in `open`, `resolved` and `closed`, it stored nothing and answered `note=not_with_desk`. Opted out still answers `note=opted_out`.
3. Second take over: resolved. It adds no event (`app/pages.py:265`, tested).
4. Search beyond the newest 1000: resolved. Every row is searched, and a cut list says so (`app/templates/console_list.html:66-68`). With 2000 extra rows in memory the list took about 0.01 s.
5. Login inside the frame: resolved with `target="_top"` (`app/templates/login.html:11`).
6. Empty list: resolved. "No conversations" and "no match" have their own sentences.
7. Tests of the new numbers and the retry button: resolved (`tests/test_pages.py:156-187`), including an NDR without `attempted_at`.
8. Scope test: resolved. It looks for the link of the other tenant's conversation in both scopes.

Of the notes, only 18 (blank lines) was fixed. Those that still matter are repeated below.

## Findings

1. **should fix** - `app/pages.py:173`: `q` is not stripped. An AWB pasted with a space before or after it finds nothing (confirmed with ` AWB1 `), and the page then says that no conversation matches. Add `.strip()`.

2. **should fix** - `app/templates/conversation.html:4,14` and `app/templates/console_list.html:51`: an NDR without a customer name gives an empty `<h1>`, the title " - Ops console" and a list row without a name (confirmed). The agent stores an empty name on purpose, so this can happen. Fall back to the AWB.

3. **note** - `app/pages.py:90`: `Origin: http://[` makes `urlsplit` raise, so the answer is a JSON 500 instead of 403 (confirmed). The POST is still refused, so this is not a hole.

4. **note** - `app/pages.py:286-293`: the form limits a desk message to 1000 characters, the server does not check it.

5. **note** - `app/pages.py:125` and `app/pages.py:287-296`: an empty message to an unknown id answers 303, not 404. The page it leads to is the 404 page.

6. **note** - `app/pages.py:276-281`: when a retry fails again with a retryable error, the page looks the same as before and the timeline gets no event. The SPEC does not ask for a message, but the desk cannot tell that the retry ran.

7. **note** - `app/pages.py:259`: one lock covers the desk buttons of all conversations. The agent holds the lock of a conversation during its TMS calls, so one slow call can make a click on another conversation wait. The API routes in `app/web.py` do not take this lock, so they can still change the state between the check and the message. Both are small at the scale of one process.

8. **note** - `app/metrics.py:13,38`: an `attempted_at` that is not a date would raise and break the list and the metrics route. From reading the code. The TMS samples hold valid times, and a missing value is handled.

9. **note** - `app/main.py:56-61`: `MESSAGE_FEE_INR` accepts `nan`, `inf` and negative numbers, which would show a meaningless cost.

10. **note** - `app/templates/console.html:37`: without a demo key every tenant is shown, as the SPEC asks, but the Scope box still says "Demo tenant".

11. **note** - `app/static/app.css:124-125`: the bar pieces for "Closed for abuse" and "Opted out" have a contrast of 2.1 and 1.6 to 1 on the page. The legend gives the counts in text, so nothing is lost.

12. **note** - `app/pages.py:90,210,240`: three lines are longer than 120 characters and pack several steps into one. Splitting them would help the owner explain them. The file is at 329 of 330 lines, so lines must be saved elsewhere.

13. **note** - `app/replies.py:247`: this file still knows only `FUTURE_DELIVERY`, so a customer who asked for a later day gets the general opener. The file is outside this piece, and finding 1 of round 1 named it already. It deserves a fix of its own.

14. **note** - `app/web.py:75-76`: the JSON body check now covers only `/api/` and `/internal/`. The SPEC does not list this change, but the HTML forms cannot work without it, and the API is guarded as before.

15. **note** - `app/templates/login.html:4`, `console.html:3`, `conversation.html:3`: a meta tag relaxes the referrer rule to `same-origin` on these pages, so that a browser sends a usable `Origin`. The reason is sound, other sites get no referrer, and the header is sent as the SPEC asks. The chat pages keep `no-referrer`.

## The points of VERIFY.md

1. Field names: good. Every field shown is returned by the agent, the database or the metrics, or is added in `app/pages.py`. The reason codes match the TMS, and `EVENTS` covers every kind that `app/agent.py` writes.
2. Markup: good. Quotes, angle brackets and `{{7*7}}` in a name, brand, AWB, message, `q`, `note`, `state` and conversation id all came out escaped. Nothing is marked safe.
3. The guard: good. Every `/console` route except the login answered 302 without a session, also with a slash at the end. Every POST there answered 403 with a foreign `Origin`. The chat needs only its id.
4. Frames: the addresses, the query and the newest mark are right, and every form that a person types in sits outside the frames. Not tried in a browser.
5. Buttons: good. The right ones are shown in each of the seven states, and one that is not shown changes nothing when its address is called by hand.
6. Numbers: they follow the SPEC, also with no conversations, nothing rescued and no `attempted_at`. The tenant filter is in every query, and the demo scope showed no other tenant.
7. The look: follows the SPEC, judged from the CSS. The lowest text contrast I worked out is 6.07 to 1 (coral on the raised panel).
8. Accessibility: controls have labels, frames have titles, focus is visible, and pages have a language and a title. Finding 2 is the exception.
9. Empty and error states: good. Each case has one clear sentence.
10. The chat link: the header is set, nothing loads from another site, and the app's own log lines hold only a hash of the id. The `gunicorn` command in the Dockerfile turns on no access log. The request log of a hosting platform would hold the path, which this code cannot change.
11. Readability: good, plain Python and HTML. The changes in older files stay within the SPEC, apart from the needed one in finding 14. The unit tests are real tests.
