# SPEC P5: the two pages (customer chat and ops console)

## Why this piece exists

The API of piece P3 has no face yet. This piece adds two pages on top of it:

1. `/chat/<conversation_id>`: the customer's chat, in the style of WhatsApp, used mostly on a phone.
2. `/console`: the ops desk screen: every conversation, filters, one conversation in full with its timeline, take over and hand back, and the numbers.

No framework and no build step: plain HTML, one CSS file and two small JavaScript files, served by Flask. The owner of this repo must explain every line in an interview, also the JavaScript. Write plain, boring, readable code.

## Deliverables

- New: `app/pages.py`, `app/static/chat.html`, `app/static/console.html`, `app/static/app.css`, `app/static/chat.js`, `app/static/console.js`, `tests/test_pages.py`
- Changed: `app/web.py`: one import line and one call, `pages.register(app, agent)`, and nothing else.

Do not create, edit or delete anything else. Do not touch `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network. Do not run pip or npm.
- No library, no CDN, no web font, no image file, no external URL of any kind. The pages must work with `Content-Security-Policy: default-src 'self'`. So: no inline `<script>`, no inline `style=""` attributes, no inline event handlers.
- JavaScript: plain modern browser JavaScript, `"use strict"`, `fetch`, `const` and `let`. Every function is declared with the `function` keyword, is short, and has a comment line directly above it. Arrow functions only as one-line callbacks.
- Never `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function` or `setAttribute("style", ...)`: build elements with `document.createElement` and set `textContent`, because messages come from strangers.
- Show and hide elements with the `hidden` attribute only (`element.hidden = true`), and put `[hidden] { display: none !important; }` into `app.css`, so that a layout rule cannot bring a hidden element back.
- Before you write JavaScript, read `app/web.py`, `app/db.py` (`newest_conversations`, `conversation_view`) and `app/metrics.py`, and use the exact field names they return. Do not guess a field name. A list row has `id, awb, brand, reason_code, language, state, outcome, customer_name, created_at, updated_at`. One conversation has `id, awb, ndr_id, brand, reason_code, language, state, outcome, pending, messages, events, chat_url` and no customer name: the header takes the name from the list row when that row is loaded.
- `ai/p5/check.py` also opens both pages in headless Chrome when it can, and reads what the scripts put on the page. If your own run prints `skip the browser checks`, read `ai/p5/check-round*.txt` from the pipeline's run when it exists.
- Line limits: `pages.py` 90, `chat.js` 170, `console.js` 430, `app.css` 430, each HTML file 140.
- Python as before: docstrings, functions of at most 40 lines, standard library and flask only.
- You are done only when `python3 ai/p5/check.py` prints `CHECK: PASS`. If `ai/p5/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## `app/pages.py`

```python
register(app, agent) -> None
```

- `GET /` redirects (302) to `/console`.
- `GET /console` sends `console.html`.
- `GET /chat/<conversation_id>` sends `chat.html` when the conversation exists (ask the agent). Otherwise it answers 404 with a short plain HTML page that says the chat link is not valid.
- Every HTML answer carries these headers: `Content-Security-Policy: default-src 'self'`, `Referrer-Policy: no-referrer` (the chat link is a secret and must not leak to other sites), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.
- The CSS and JavaScript files are served from `/static/`.

## The look (both pages)

The owner's taste for tools that show data: clean, calm, information first. Colour is rare and means something.

- Dark, but never pure black: page background `#0b0911` with a soft gradient towards `#15101d`; panels one step lighter; hairline borders.
- Text off-white, secondary text a muted grey. Grey by default, colour only for what needs attention.
- Warm accents only, no blue anywhere: coral `#ff6b5e` (needs the desk now), amber `#f5a524` (waiting for the customer), lime `#a3e635` (delivery rescued), violet `#a78bfa` (a person has taken over). Check that text on these has enough contrast (WCAG AA).
- Type: the system font stack (`system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`), with real weight: headings 700 to 800, body 400 to 500, numbers in `ui-monospace, "SF Mono", Menlo, monospace`. Body text at least 15px, inputs at least 16px.
- Use the whole width on large screens. No narrow centred column on the console.
- Motion is short and quiet: 150 to 200 ms on hover and when a new message arrives. Hover on a row or a button changes the border colour and lifts it by 1px. Wrap all motion in `@media (prefers-reduced-motion: no-preference)`.
- Visible keyboard focus with `:focus-visible`. Every control has a label or an `aria-label`. Buttons are real `<button>` elements.
- All design values are CSS custom properties at the top of `app.css`.
- Never show filler. An empty list says in one sentence why it is empty.

## The chat page (`chat.html`, `chat.js`)

- Mobile first: it must look right at 360px wide. On a wide screen the chat sits in a centred column of at most 520px.
- A header with the brand name and the line "Delivery help from Dellivery".
- The message list (`id="messages"`, `aria-live="polite"`): the agent's and the desk's messages on the left, the customer's on the right, each with its time (hours and minutes, local time). A desk message carries the small label "Support team".
- The form (`id="message-form"`) with a text input (`id="message-input"`, `maxlength="1000"`) and a send button. Enter sends.
- `chat.js` reads the conversation id from the address, loads `GET /api/chat/<id>`, and loads it again every 3 seconds while the tab is visible (pause when `document.hidden`). It only adds messages that are new. It keeps the view scrolled to the newest message unless the customer has scrolled up.
- Sending: `POST /api/chat/<id>/messages`. Show the customer's own message at once, disable the form until the answer is back, then show the replies. On an error show one calm line above the form ("Could not send. Please try again.") and keep the typed text.
- When the state is `opted_out` or `closed`, the form is hidden and one line says the chat is closed.

## The console page (`console.html`, `console.js`)

Layout on a wide screen: a slim top bar, then two columns: the list on the left (about one third), the open conversation on the right. Below 900px the columns stack and the open conversation covers the list, with a back button.

1. **Login** (`id="login-form"`): shown whenever an API call answers 401. A password field and a button. `POST /api/console/login`. A wrong password shows one line of text. A "Log out" button in the top bar calls `/api/console/logout`.
2. **The numbers** (`id="metrics-line"`), from `GET /api/console/metrics`, refreshed every 10 seconds. Not a grid of boxes. One sentence with the numbers set in the monospace face (a percentage always with one decimal, `toFixed(1)`), for example: "124 customers contacted. 58 deliveries rescued (46.8%). 6 waiting for the desk. Half of the resolved ones took under 14 min." Under it one thin horizontal bar (`id="outcome-bar"`) split by outcome, built from `<span>` elements whose width comes from a CSS class per outcome and a `--share` custom property set with `element.style.setProperty` (that is allowed by the CSP; inline style attributes in the HTML are not), with a small legend. When the metrics hold `cost_inr_per_rescued`, add the sentence "The AI cost per rescued delivery is INR x."
3. **Filters**: state (`id="filter-state"`), reason (`id="filter-reason"`), language (`id="filter-language"`), brand (`id="filter-brand"`) as `<select>` elements, and a text box (`id="filter-search"`) that narrows the loaded rows by name or AWB in the browser. Changing a select reloads the list with the query parameters of `GET /api/console/conversations`.
4. **The list** (`id="conversation-list"`), refreshed every 5 seconds while the tab is visible. One row per conversation: customer name, brand, the reason in plain words ("Could not reach customer", "Address problem", "Asked for a later day", "Refused at the door", "No cash ready"), the language, how long ago it changed ("3 min ago"), and a state mark. The state mark is grey text for most states; only `needs_human` (coral) and `human` (violet) get colour, and `resolved` rows with a rescued outcome get a small lime dot. Rows are buttons: click or Enter opens the conversation. The open row stays marked. Opening a conversation puts its id into the address as `#<conversation_id>`, and the address `/console#<conversation_id>` opens that conversation directly, so the desk can share a link to one conversation.
5. **The open conversation** (`id="conversation-view"`), from `GET /api/console/conversations/<id>`, refreshed every 3 seconds while open:
   - a header: AWB, brand, reason, state, outcome (and the name when the list row is loaded), and a link "Open the customer's chat" (`id="chat-link"`, opens `chat_url` in a new tab with `rel="noopener"`);
   - the messages, in the same bubble style as the chat page, with the sender named ("Agent", "Customer", "Support team");
   - the timeline (`id="timeline"`): every event with its time, in plain words where possible, and the raw kind for the rest;
   - "Take over" (`id="takeover-button"`) and "Hand back to the agent" (`id="handback-button"`); only the one that makes sense is enabled;
   - the desk's message form (`id="desk-message-form"`), enabled only while the state is `human`.
6. **A test NDR** (`id="test-ndr-button"`): opens a small form (reason, language, customer name), calls `POST /api/console/test-ndr`, then opens the new conversation and shows its chat link. This is how a visitor tries the whole flow. An answer with `NO_DEMO_KEY` shows one line that says the demo tenant is not set up.

Every failed request shows one calm line in a status area (`id="status"`, `aria-live="polite"`); the page keeps working.

## Tests (`tests/test_pages.py`)

At least 8 test methods with Flask's test client: the three routes, the 404 page, the four headers, the static files, and that no page or script holds an external URL.
