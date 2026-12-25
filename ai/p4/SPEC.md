# SPEC P4: an LLM that helps to understand, and the eval harness

## Why this piece exists

The rules of piece P2 understand the wordings we have seen. Real customers write other things. This piece adds a small LLM (Claude Haiku 5.5) for two cases only:

1. the rules found nothing (`unclear`), or
2. the rules contradict each other (for example "do not cancel, come tomorrow").

The design rule stays: **the LLM proposes, code decides.** The LLM only names an intent and a day or slot. It never writes a reply, never sees an address, a phone number or a name, and never calls the TMS. Every write still needs the customer's yes.

It also adds the eval harness that the contest asks for: outcome accuracy on the 300 sample conversations, and the cost per rescued shipment.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Deliverables

- New: `app/llm.py`, `eval/run_eval.py`, `tests/test_llm.py`
- Changed, only as described below: `app/understand.py`, `app/agent.py`, `app/db.py`, `app/metrics.py`, `app/main.py`, `app/web.py` (one line), `.env.example`, and the test files of the changed modules.

Do not create, edit or delete anything else. Do not touch `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip. No real call to the LLM API: tests use a fake.
- Python 3.11 to 3.15. `app/llm.py` and `eval/run_eval.py` use the standard library only (plus `app` and `tests` imports).
- No `async`, no metaclasses, no clever one-liners. Names are full words. Every function at most 40 lines. `app/llm.py` at most 220 lines, `eval/run_eval.py` at most 230 lines. The changed files may grow by at most 60 lines each.
- Every class and function has a docstring of one to three sentences: what it does and why.
- Never log the message text, the masked text, the LLM's answer text or the API key. Log the status and the token counts.
- You are done only when `python3 ai/p4/check.py` prints `CHECK: PASS`. If `ai/p4/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## Facts about the API (read from the Claude Platform docs on 2026-12-25)

- `POST https://api.anthropic.com/v1/messages` with headers `x-api-key: <key>`, `anthropic-version: 2026-10-21`, `content-type: application/json`.
- Body: `{"model": "claude-haiku-5-5", "max_tokens": 1024, "system": "...", "messages": [{"role": "user", "content": "..."}], "output_config": {"effort": "low"}}`.
- For this model do not send `temperature`, `top_p` or `top_k`, and do not send a `thinking` field. The model thinks by itself; `output_config.effort` controls how much.
- The answer has `"content"`, a list of blocks. Take the first block whose `"type"` is `"text"` and read its `"text"`. Other block types can come before it. `"usage"` holds `"input_tokens"` and `"output_tokens"`.
- Price: 0.10 USD per million input tokens and 0.50 USD per million output tokens.
- These facts were not yet tried with a real key. Keep the URL, the version, the model and the two prices as named constants at the top of `app/llm.py`.

## `app/llm.py`

```python
API_URL, API_VERSION, DEFAULT_MODEL, USD_PER_MILLION_INPUT, USD_PER_MILLION_OUTPUT
ALLOWED_INTENTS = ("reattempt", "prepaid", "rto", "opt_out", "abusive", "promise_request", "yes", "no", "unclear")

build_request(masked_text, context, model=DEFAULT_MODEL) -> dict     # the JSON body
parse_answer(answer) -> dict | None                                  # the parsed API answer -> our dict, or None
cost_usd(input_tokens, output_tokens) -> float
http_post(url, headers, body, timeout_seconds) -> (status, parsed_json_or_None)   # urllib, never raises for HTTP errors
make_classifier(api_key, post=http_post, model=DEFAULT_MODEL, timeout_seconds=8.0) -> classify
classify(masked_text, context) -> dict | None
```

- `context` is a dict with `reason_code`, `state` and `pending_kind` (the kind of the action the agent is waiting on, or `None`). `build_request` puts these three and the masked text into the user message.
- The system prompt explains the job in plain words: you read one chat message of a customer whose delivery failed; answer with one JSON object and nothing else: `{"intent": ..., "day_offset": ..., "weekday": ..., "day_of_month": ..., "slot": ...}`. It defines each allowed intent in one line, says that anything off-topic or unknown is `unclear`, that `day_offset` is 0 for today to 3, `weekday` is 0 for Monday to 6 for Sunday, `slot` is morning, afternoon or evening, and that unknown values are `null`. It gives about ten short examples across English, Hinglish, Hindi and Tamil. The examples are invented and hold no names, phones or addresses.
- `parse_answer` returns `{"intent", "day_offset", "weekday", "day_of_month", "slot", "input_tokens", "output_tokens"}`. It accepts the JSON object alone or inside a code fence. It returns `None` when there is no text block, the text is not a JSON object, the intent is not in `ALLOWED_INTENTS`, or a value is out of range (`day_offset` 0 to 3, `weekday` 0 to 6, `day_of_month` 1 to 31, `slot` one of the three; each may be `None`). Missing usage counts are 0.
- `classify` returns the parsed dict, or `None` on any failure: a status other than 200, an exception from `post`, or `parse_answer` returning `None`. It never raises. On failure it logs one WARNING line with the status or the exception class.

## Changes

### `app/understand.py`

Add the key `conflict` (bool) to the result. It is `True` when the message matches more than one of these groups: the rto phrases of rule 7, the prepaid phrases of rule 8, the day, weekday, date or slot words of rule 9. It is also `True` when a cancel word comes right after a negation: "do not cancel", "don't cancel", "dont cancel", "cancel mat", "mat cancel", "रद्द मत". The `intent` stays what the rules gave. Example: `do not cancel, come tomorrow evening` has `conflict` true; `Please come tomorrow evening` has it false.

### `app/db.py`

Add the table `llm_calls` (`id` text primary key, `conversation_id`, `intent`, `input_tokens`, `output_tokens`, `cost_usd` real, `at`). Portable SQL only, as before.

### `app/agent.py`

When all of these hold, ask the LLM before acting on a message:

- `self.classify` is not `None`;
- the rules said `unclear`, or `conflict` is true;
- the message was not taken as the answer to one of our own address questions;
- the pending action is not an address draft, and the message holds no run of 5 to 7 digits. Address text never goes to the LLM.

Then:

1. `masked = pii.mask(text, names=[customer name])`. Call `self.classify(masked, context)` inside a `try`: any exception counts as `None`.
2. Store one row in `llm_calls` (the intent, or `failed`; the token counts; `llm.cost_usd`) and one event `LLM_USED` whose detail is the intent or `failed`.
3. A result of `None`: go on with what the rules said. Otherwise the intent, `day_offset`, `weekday`, `day_of_month` and `slot` of the LLM replace those of the rules. The language stays the one the rules found. Everything after that is unchanged: the same confirmations, the same checks, the same templates.

### `app/metrics.py`

`compute_metrics(database, usd_inr=90.0)` adds `llm_calls` (count), `llm_cost_usd` (sum, 6 decimals) and `cost_inr_per_rescued` (`llm_cost_usd * usd_inr / rescued`, 4 decimals, `None` when nothing was rescued). `app/web.py` passes `settings.get("usd_inr", 90.0)`; that is its only change.

### `app/main.py` and `.env.example`

- `ANTHROPIC_API_KEY` (optional): when set, the agent gets `make_classifier(key, model=...)`. When missing, the agent runs on rules alone.
- `LLM_MODEL` (optional, default `claude-haiku-5-5`).
- `USD_INR` (optional, default 90.0): the exchange rate for the cost number. Goes into the settings as `usd_inr`.

## `eval/run_eval.py`

`python3 eval/run_eval.py [--pack pack] [--llm]`

- It replays every conversation of `<pack>/sample_conversations.jsonl` through a fresh `Agent` against `tests.fake_tms.FakeTms`, with the pincodes of `fixtures/pincodes.json` marked serviceable and a fixed Monday as today.
- For each conversation it compares the result with `gold`: the TMS state for `reattempt` (date is today plus `day_offset`, and the slot), `address_update` (line1, landmark, pincode), `prepaid` and `rto`; `opted_out` true for `opt_out`; no write for `close_politely`, `redirect` and `no_promise`; one reminder and then state `needs_human` for `no_reply`. `ai/p2/check.py` holds the same rules; you may read it.
- It prints a table of accuracy per gold action and per language, then these lines: `LLM calls: <n>`, `LLM cost: <usd> USD`, `cost per rescued shipment: <inr> INR` (or `n/a` when nothing was rescued).
- Without `--llm` it uses no classifier. With `--llm` it builds the real classifier from `ANTHROPIC_API_KEY` (that mode is run by hand, never in tests).
- The last line is `overall: <number>%`. The exit code is 0 when the overall accuracy is at least 97%, otherwise 1.

## Tests

At least 20 new test methods. Cover `build_request` (no temperature, no thinking, effort low, no raw text other than the masked text), `parse_answer` (plain JSON, fenced JSON, a thinking block before the text block, bad JSON, bad intent, out-of-range values), `classify` (success, status 500, exception from `post`), the agent with a fake classifier (the masked text holds no name and no phone; the LLM's intent is used; `None` falls back to the rules; an address message and a message during an address draft never reach it), the `conflict` flag, the `llm_calls` row, the three new metrics, and `eval/run_eval.py` on a small pack file written by the test.
