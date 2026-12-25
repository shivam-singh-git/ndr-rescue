# Points for the verifier of piece P5

The checks cannot judge these. Judge each one by reading the code and by trying things. You may start the app on `127.0.0.1` and use `curl`.

1. Field names. For every `fetch` in `chat.js` and `console.js`, compare each field the script reads with what `app/web.py`, `app/db.py` and `app/metrics.py` really return. A field that does not exist is a must fix.
2. No way to inject markup. Every text from the server or from a customer reaches the page through `textContent`. An `href` built from data starts with `/chat/`.
3. The scripts are readable for a person who knows Python well and JavaScript a little: short functions, plain names, a comment above each function that says what it is for.
4. Polling: it pauses while the tab is hidden, a failed request does not stop the next one, a 401 shows the login form, and two answers that arrive out of order cannot show an old conversation in the open view.
5. The forms cannot send twice, Enter works, the typed text survives a failed send, and the buttons are enabled only when their action makes sense.
6. Accessibility: every control has a label, focus is visible, live regions are polite, and the text colours have enough contrast on their backgrounds (work the contrast ratios out from the values in `app.css`; 4.5 to 1 for body text).
7. The look follows the SPEC: dark but not black, warm accents, no blue, grey by default and colour only where it means something, the full width on a large screen, a usable layout at 360px, no grid of number boxes, quiet motion that respects `prefers-reduced-motion`.
8. Empty and error states: an empty list, no open conversation, a failed request and a wrong password each give one clear sentence and no blank panel.
9. The chat link is a secret: `Referrer-Policy: no-referrer` is set, the page loads nothing from another site, and the conversation id is not written to a log.
10. `app/web.py` changed by the import and the one call only. The unit tests are real tests.
