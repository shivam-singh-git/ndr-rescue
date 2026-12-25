# SPEC P8: a clock inside the service, and three gaps from the last review

## Why this piece exists

1. The service may run on a host that has no scheduler (a free container host). There, nobody calls `/internal/tick` and `/internal/poll` every minute. A small thread inside the web process must be able to do that job. On Cloud Run the thread stays off, because Cloud Run gives no CPU between requests; there the scheduler calls the two endpoints.
2. The verifier of piece P7 passed it and left three "should fix" findings and one note about emoji (`ai/p7/VERDICT.md`, findings 1 to 3 and note 11). Two of them can still lead to a return that the customer did not ask for. Read them first.

The owner of this repo must explain every line in an interview. Write plain, boring, readable code.

## Files

- New: `app/clock.py`, `tests/test_clock.py`
- Changed, only as described below: `app/web.py`, `app/main.py`, `app/agent.py`, `app/understand.py`, `.env.example`, and the test files of these modules.

Do not touch anything else, and nothing inside `ai/`, `scripts/`, `fixtures/`, `docs/`, `pack/`, `eval/`.

## Rules

- Work only inside this folder. Do not edit anything inside `ai/`. No git commands. No network except `127.0.0.1`. Do not run pip.
- Python 3.11 to 3.15, the standard library and `flask` only. No `async`. Every function at most 40 lines, every class and function with a docstring.
- Line limits: `clock.py` 80, `agent.py` 790, `understand.py` 455, `web.py` 365, `main.py` 135. The checks of earlier pieces may report their older, lower limits; that is the only failure they may report.
- `python3 ai/p2/check.py` replays the 300 samples. It must stay at 300 of 300.
- You are done only when `python3 ai/p8/check.py` prints `CHECK: PASS`. If `ai/p8/VERDICT.md` exists and starts with `VERDICT: FAIL`, fix every finding in it.

## A. The clock (`app/clock.py`)

```python
class Clock:
    def __init__(self, tick, poll=None, seconds=60, sleep=time.sleep): ...
    def run_once(self) -> dict
    def run_forever(self) -> None
    def start(self) -> "Clock"
    def stop(self) -> None
```

- `tick` and `poll` are functions without arguments. `poll` may be `None`. The clock keeps the pause in the attribute `seconds`.
- `run_once` calls `tick`, then `poll` when there is one. An exception from either is caught, logged as one WARNING with the type of the error only, and does not stop the other call. It returns `{"tick": "ok" or "failed", "poll": "ok", "failed" or "off"}`.
- `run_forever` repeats: sleep `seconds` with the given `sleep` function, then `run_once`, until `stop` was called. It never raises.
- `start` runs `run_forever` in a daemon thread named `ndr-clock` and returns the clock. Calling `start` twice starts one thread only.
- The module docstring says in two or three sentences when this is used and when not (see "Why").

### Wiring

- `app/web.py`: move what the two internal routes do into two functions without arguments inside `create_app`, `run_tick()` and `run_poll()`. The routes call them. When `settings.get("internal_clock")` is true, `create_app` starts a `Clock(run_tick, run_poll or None, seconds=settings.get("clock_seconds", 60))`; `poll` is `None` when there is no demo key. The clock object, or `None`, is kept in `app.extensions["ndr_clock"]`.
- `app/main.py`: `INTERNAL_CLOCK` (`1` turns it on, default off) and `CLOCK_SECONDS` (whole number, default 60). List both in `.env.example`, with the note that it must stay off on Cloud Run and that the service must then run with one worker process.

## B. Three gaps

### B1. "Do not cancel" drops a waiting return (`app/agent.py`)

When the pending action is a return (`rto`) and the customer's message matches the keep-order phrases, the agent treats it as a no to that return, whatever the LLM says and also when there is no LLM: the pending return is dropped and the customer gets the usual `ask_again` text. `Yes, correct` after that writes nothing.

### B2. More ways to say "do not cancel" (`app/understand.py`)

Add to the keep-order phrases: `cancel nahi`, `cancel na`, `never cancel`, `not cancel`, `रद्द न`, `रद्द नहीं`, `कैंसिल मत`, `कैंसल मत`, and for Tamil, as a part of the text: `ரத்து செய்ய வேண்டாம்`, `ரத்து செய்யாத`, `ரத்து வேண்டாம்`. The rule of P7 holds for all of them: never `rto`, `conflict` true.

### B3. A text from the desk closes the open question (`app/agent.py`)

`send_as_human` sets `confirm_open` to false, like any other text that is not the confirmation question. A yes after a desk message gets the confirmation question again and writes nothing.

### B4. Only a few emoji may stand in a yes (`app/understand.py`)

P6 drops every emoji before the words are compared. Keep that for all other intents. For a yes, the rule is now closed: a message is a `yes` only when every emoji or symbol in it is one of 👍 👌 ✅ ✔ 🙏 🙂 😊 👏 (with or without a skin tone). `ok ❓`, `ok 🚫` and `ok 🤔` are not a `yes`. The no-symbols of P7 stay as they are.

## Tests

At least 14 new test methods: the clock (`run_once` with a failing tick, a failing poll, no poll; `run_forever` with a fake sleep; `start` twice), the wiring through `create_app`, and one or more per item of section B.
