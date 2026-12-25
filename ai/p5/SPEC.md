# SPEC P5: the customer chat page and the ops console, rendered on the server

## Why this piece exists

The API has no face yet. This piece adds two things on top of it:

1. `/chat/<conversation_id>`: the customer's chat, in the style of WhatsApp, used mostly on a phone.
2. `/console`: the screen of the ops desk: every conversation, filters, one conversation in full with its timeline, take over and hand back, and the numbers.

Everything is rendered on the server with Flask's Jinja templates. There is no JavaScript at all: forms send data, and small frames reload themselves to show new messages. The owner of this repo knows Python well and JavaScript little, and he must explain every line in an interview. Write plain, boring, readable code.

## Files

- New: `app/pages.py`, `app/templates/` with `base.html`, `login.html`, `console.html`, `console_list.html`, `conversation.html`, `thread.html`, `chat.html`, `chat_messages.html`, `not_found.html`, and `app/static/app.css`, `tests/test_pages.py`
- Changed, only as described below: `app/web.py`, `app/metrics.py`, `app/db.py`, `app/agent.py`, `app/main.py`, `.env.example`, and the test files of these modules.

Do not create, edit or delete anything else. Do not touch `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip or npm.
- No JavaScript: no `<script>` tag, no `.js` file, no `on...=` attribute. No inline `style=""` attribute and no `<style>` block. No library, no CDN, no web font, no image file, no address outside this site.
- Templates use Jinja's automatic escaping (the default for `.html` files). Never `|safe`, never `Markup`. Messages come from strangers.
- Python as before: the standard library and `flask` only, docstrings, functions of at most 40 lines, no `async`.
- Line limits: `pages.py` 330, each template 120, `app.css` 430. `agent.py`, `db.py`, `metrics.py`, `web.py` and `main.py` may each grow by at most 30 lines. The checks of earlier pieces may report their older line limits; that is expected, and it is the only failure they may report.
- Read `app/web.py`, `app/agent.py`, `app/db.py` and `app/metrics.py` before you write a template, and use the real field names. Do not guess one.
- You are done only when `python3 ai/p5/check.py` prints `CHECK: PASS`. If `ai/p5/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## Small changes in older files

1. `app/web.py`: import `pages` and call `pages.register(app, agent, settings)` in `create_app`. Move the body of the test-NDR route into one function that the API route and the console form both call. Pass the new metric arguments (below). Nothing else.
2. `agent.list_conversations(..., tenant=None)`: with a tenant, only that tenant's conversations. The rows also carry `tenant`.
3. `app.metrics.compute_metrics(database, usd_inr=90.0, tenant=None, message_fee_inr=0.0)`. Every old key keeps its meaning. With a tenant, only that tenant counts. New keys:
   - `messages_sent`: messages whose sender is the agent or the desk.
   - `new_ndrs`: conversations whose `attempted_at` is not earlier than the moment the first counted conversation was created. These deliveries failed after we went live.
   - `contacted_in_30_min`: those of them whose conversation was created within 30 minutes of `attempted_at`. `contacted_in_30_min_percent`: one decimal, `None` when `new_ndrs` is 0.
   - `channel_cost_inr`: `messages_sent` times `message_fee_inr`, two decimals.
   - `cost_inr_per_rescued` is now the LLM cost in INR plus `channel_cost_inr`, divided by `rescued` (four decimals, `None` when nothing was rescued). With a fee of 0 it equals the old value.
4. `app/main.py` reads `MESSAGE_FEE_INR` (default 0) into the setting `message_fee_inr`. List it in `.env.example` with the comment that it is the fee of the messaging provider per message.

## `app/pages.py`

```python
register(app, agent, settings) -> None
```

Every HTML answer of this module carries: `Content-Security-Policy: default-src 'self'; frame-ancestors 'self'`, `Referrer-Policy: no-referrer` (the chat link is a secret), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.

Times are shown in India time as `HH:MM`. "How long ago" is worked out on the server ("just now", "3 min ago", "2 h ago", "4 d ago").

### The customer chat

- `GET /chat/<id>`: the page. A header with the brand and the line "Delivery help from Dellivery". A frame, `<iframe id="messages-frame" title="Messages" src="/chat/<id>/messages#newest">`. A form, `<form id="message-form" method="post" action="/chat/<id>/send">`, with `<input id="message-input" name="text" maxlength="1000" required autofocus>` and a send button. In the states `opted_out` and `closed` there is no form, only one line that says the chat is closed. An unknown id gets the 404 page (`not_found.html`, status 404).
- `GET /chat/<id>/messages`: the content of the frame. Every message with its time: the agent's and the desk's on the left, the customer's on the right. A desk message carries the small label "Support team". The last message has `id="newest"`. The page reloads itself: `<meta http-equiv="refresh" content="4; url=/chat/<id>/messages#newest">`.
- `POST /chat/<id>/send`: the form field `text` goes to `agent.receive`. If that raises anything other than "not found" and the agent has `fail_safe`, call `agent.fail_safe(id)`. Then answer `303` to `/chat/<id>`. An empty text, or one longer than 1000 characters, stores nothing and also answers `303`.

### The console

A session guards every `/console...` route except the login. Use the same session flag as the API login in `app/web.py`, so one login opens both. Without a login: `302` to `/console/login`.

Every `POST` under `/console` with an `Origin` header whose host is not the host of the request answers `403`. This and the `SameSite=Lax` cookie keep another site from clicking the desk's buttons.

- `GET /console/login`: a form (`id="login-form"`, `method="post"`) with a password field. `POST /console/login` compares with `hmac.compare_digest`. Right: `303` to `/console`. Wrong: the form again with one line of text, status `401`.
- `POST /console/logout`: `303` to `/console/login`.
- `GET /` answers `302` to `/console`.
- `GET /console`: the top bar (the title, a "Log out" button), the filter form (`id="filters"`, `method="get"`): `<select>` elements named `state`, `reason_code`, `language`, `brand` and `scope`, a text box named `q` (name or AWB), an "Apply" button. Then the test form (`id="test-ndr-form"`, `method="post"`, `action="/console/test-ndr"`) with a reason, a language and a customer name: it lets a visitor try the whole flow. Then the frame `<iframe id="list-frame" title="Conversations" src="/console/list?...">` with the same query.
- `GET /console/list`: the content of the frame, reloading itself every 5 seconds with the same query. First the numbers, then the list.
  - The numbers (`id="metrics-line"`) are sentences, not a grid of boxes. Numbers are set in the monospace face, a percentage always with one decimal. For example: "124 customers contacted. 58 deliveries rescued (46.8%). 6 waiting for the desk. Half of the finished ones took under 14.0 min." When `new_ndrs` is above 0: "Of 12 new NDRs, 11 got the first message within 30 minutes (91.7%)." Then the cost: "Cost per rescued delivery: INR 0.0027." and, when the fee is 0, "Message fees are not set, so this is the AI cost only."
  - Under it one thin bar (`id="outcome-bar"`): an inline `<svg>` with one `<rect>` per outcome, its `x` and `width` in percent, coloured by a CSS class per outcome, and a small legend in text.
  - The list (`id="conversation-list"`): one row per conversation, each row a link `<a href="/console/c/<id>" target="_top">`: customer name, brand, the reason in plain words ("Could not reach customer", "Address problem", "Asked for a later day", "Refused at the door", "No cash ready"), the language, how long ago it changed, and the state. The state is grey text, except `needs_human` (coral) and `human` (violet); a rescued one gets a small lime dot. `q` narrows the rows by name or AWB, ignoring case. An empty list says in one sentence that nothing matches.
  - `scope`: `demo` (the default) shows only the conversations of the demo tenant, `pii.tenant_id(settings["demo_tms_api_key"])`. `all` shows every tenant, so a tester can find a conversation made through the test hooks. Without a demo key, everything is shown.
- `GET /console/c/<id>`: one conversation. A link back to the list. A header: name, AWB, brand, reason, state, outcome. A link "Open the customer's chat" (`id="chat-link"`, `href="/chat/<id>"`, `target="_blank"`, `rel="noopener"`). The buttons, each its own small `POST` form, and only the ones that make sense: "Take over" (`id="takeover-button"`, not in the states `human` and `opted_out`), "Hand back to the agent" (`id="handback-button"`, only in `human`), "Retry the TMS write" (`id="retry-button"`, only when the pending action holds a key and the state is `needs_human` or `awaiting_confirmation`, and only if the agent has `retry_write`). The desk's message form (`id="desk-message-form"`, only in `human`). Then the frame `<iframe id="thread-frame" title="Messages and timeline" src="/console/c/<id>/thread#newest">`. An unknown id gets the 404 page.
- `GET /console/c/<id>/thread`: the content of that frame, reloading every 4 seconds: the messages with the sender named ("Agent", "Customer", "Support team"), and the timeline (`id="timeline"`): every event with its time, in plain words where you can, and its raw kind and detail next to it.
- `POST /console/c/<id>/takeover`, `/handback`, `/retry`, `/message` (field `text`): call the agent and answer `303` back to `/console/c/<id>`. A desk message to a customer who opted out is refused by the agent: go back with `?note=opted_out`, and the page shows one line that says why.
- `POST /console/test-ndr` (fields `reason_code`, `language`, `customer_name`): make the test NDR and its conversation, then `303` to its page. On a failure go back to `/console?note=...`, and the page says in one line what went wrong (no demo key, the TMS refused the key, the TMS is not reachable).

## The look

The owner's taste for tools that show data: clean, calm, information first. Colour is rare and means something.

- Dark, but never pure black: page background `#0b0911` with a soft gradient towards `#15101d`; panels one step lighter; hairline borders.
- Text off-white, secondary text a muted grey. Grey by default, colour only for what needs attention.
- Warm accents only, no blue anywhere: coral `#ff6b5e` (needs the desk now), amber `#f5a524` (waiting for the customer), lime `#a3e635` (delivery rescued), violet `#a78bfa` (a person has taken over). Text on these needs enough contrast (WCAG AA).
- Type: the system font stack (`system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`) with real weight: headings 700 to 800, body 400 to 500, numbers in `ui-monospace, "SF Mono", Menlo, monospace`. Body text at least 15px, inputs at least 16px.
- The console uses the whole width of a large screen. The chat page is built for a phone first (360px wide) and sits in a centred column of at most 520px on a wide screen. The frames have no border and fill their column.
- Motion is short and quiet: 150 to 200 ms on hover. A row or a button changes its border colour and lifts by 1px. All motion sits inside `@media (prefers-reduced-motion: no-preference)`.
- Visible keyboard focus with `:focus-visible`. Every control has a label or an `aria-label`. Every frame has a `title`.
- All design values are CSS custom properties at the top of `app.css`.
- Never show filler. An empty state says in one sentence why it is empty.

## Tests (`tests/test_pages.py`)

At least 15 test methods with Flask's test client: every route, the login guard, the `Origin` guard, the 404 page, the headers, escaping of a message that holds HTML, the scope switch, the new numbers.
