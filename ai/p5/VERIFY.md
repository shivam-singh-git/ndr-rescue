# Points for the verifier of piece P5

The checks cannot judge these. Judge each one by reading the code and by trying things with Flask's test client.

1. Field names. For every value a template shows, check that `app/agent.py`, `app/db.py` or `app/metrics.py` really returns it. A field that does not exist is a must fix.
2. No way to inject markup. Automatic escaping is on for every template, nothing is marked safe, and no value from a customer, an NDR or the query string ends up in an attribute or a URL without escaping. Try names, brands, notes and `q` values that hold quotes and angle brackets.
3. The guard. Every `/console...` route except the login needs the session, including every `POST` and every frame. The `Origin` check covers every `POST` under `/console`. The chat routes need only the conversation id.
4. The frames reload with the right address and query, the newest message is marked, and a page that reloads never loses what a person is typing (the forms sit outside the frames).
5. The buttons shown fit the state, and a button that is not shown also does nothing when its address is called by hand.
6. The numbers. `new_ndrs`, `contacted_in_30_min`, `messages_sent`, `channel_cost_inr` and the cost per rescued delivery follow the SPEC, also with no conversations, with nothing rescued, and with an NDR that has no `attempted_at`. The tenant filter leaks no other tenant into the demo scope.
7. The look follows the SPEC: dark but not black, warm accents, no blue, grey by default and colour only where it means something, the full width on a large screen, a usable chat at 360px, no grid of number boxes, quiet motion. Work out the contrast of the text colours on their backgrounds from `app.css` (4.5 to 1 for body text).
8. Accessibility: every control has a label, every frame has a title, focus is visible, the pages have a language and a title.
9. Empty and error states each give one clear sentence: no conversations, no match, a wrong password, a refused desk message, a failed test NDR, an unknown id.
10. The chat link is a secret: `Referrer-Policy: no-referrer` is set, nothing is loaded from another site, and the conversation id is in no log line.
11. The readability of `app/pages.py` and the templates for a person who knows Python and HTML but no JavaScript. The changes in the older files are only the ones the SPEC allows, and the unit tests are real tests.
