# NDR Rescue: save failed deliveries on WhatsApp

Built for the India AI Open, Round 2 (Forward Deployed Engineer, Build), on the Dellivery pilot pack.

When a delivery fails, the courier files an NDR (non-delivery report). This service messages the customer within minutes, understands the answer in English, Hinglish, Hindi or Tamil, asks for a yes, and then writes the result to the TMS: a new delivery slot, a corrected address, a switch to online payment, or a return. The ops desk sees every chat and can take over.

- **Live site:** https://ndr-rescue-m2ua.onrender.com
- **Ops console login:** password `desk-194rz9ye8p` (one shared desk login, no user name)
- **How it is built:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **What I learned from the pack before building:** [docs/discovery.md](docs/discovery.md)

## Try it in two minutes

1. Open the live site and log in with the password above.
2. Under **Try the whole flow**, pick a reason and a language and press **Make a test NDR**. This creates a real NDR in the TMS sandbox and opens its conversation.
3. Press **Open the customer's chat** and answer as the customer, for example `kal shaam ko aa jao`, then `haan`.
4. Go back to the console. The timeline shows each step, and the TMS now holds the booked re-attempt.

The chat page stands in for WhatsApp. The contest drives the same agent through two hooks:

```
POST /api/eval/conversations                  {"awb": "...", "tms_api_key": "..."}
POST /api/eval/conversations/{id}/messages    {"text": "..."}
```

They are switched on with `EVAL_HOOKS=1` (on, on the live site). An answer comes back only after the agent has finished acting, including the write to the TMS.

## Feature status

| # | Item | Status | Where |
|---|---|---|---|
| M1 | Discovery note | done | `docs/discovery.md` |
| M2 | TMS client | done | `app/tms_client.py`: stays under the 30 calls per minute limit, waits when told to, retries server errors, sends an Idempotency-Key with every write, reads the shipment back when an answer is lost |
| M3 | Conversation agent | done | `app/agent.py`, `app/understand.py`, `app/replies.py`: five NDR reasons, four languages, a yes before every write |
| M4 | Write-back and timeline per shipment | done | `tms_writes` and `events` tables, shown in the console |
| M5 | Ops console | done | list with filters, outcome bar, conversation view, take over, hand back, retry a failed write, write as the desk |
| M6 | Safety | done | names, phones and long numbers masked before the LLM and kept out of logs; fixed templates, so no promise of refunds or discounts; STOP opts out at once |
| G1 | Eval harness and cost per rescued shipment | done | `eval/run_eval.py`, numbers below |
| G2 | Per-brand configuration | not built | only the list of pilot brands (`PILOT_BRANDS`) |
| Bonus | Voice call | not built | |
| Bonus | Pincode serviceability check | done | a new pincode is checked with the TMS before the customer is asked to confirm |
| Bonus | Replies in Hindi and Tamil script | done | not yet reviewed by a native Tamil speaker |

## Numbers

All measured, none estimated. Dates are in December 2026. The 300 pack samples are the ones the rules were built against, so 300 of 300 shows that the rules cover the pack. It does not say how the agent does on wordings it has never seen.

| What | Result | How |
|---|---|---|
| Pack samples replayed offline | 300 of 300 right | `python eval/run_eval.py --pack pack`, 25 Dec |
| LLM use on those 300 | 18 calls, USD 0.0028 in total | same run with `--llm` |
| Cost per rescued shipment | Rs 0.0014 | LLM cost only, at Rs 90 per US dollar; a WhatsApp fee per message is extra and can be set with `MESSAGE_FEE_INR` |
| Live site, 8 scripted flows against the real sandbox | 8 of 8 right in the TMS | 25 Dec |
| Live site, Plum samples replayed through the hooks | 56 of 56 right in the TMS | 25 Dec |
| Answer time per message on the live site | typical 1.3 s, slowest 1.9 s | 22 requests, 25 Dec |
| Unit tests | 333, no network needed | `python -m unittest discover -s tests -t .` |

## Run it yourself

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set CONSOLE_PASSWORD, SECRET_KEY, INTERNAL_TOKEN at least
set -a; . ./.env; set +a
python -c "from app.main import app; app.run(port=8080, threaded=True)"
```

- Every setting is explained in [.env.example](.env.example). Without `DATABASE_URL` it uses a local SQLite file. Without `ANTHROPIC_API_KEY` it runs on rules alone.
- Tests: `python -m unittest discover -s tests -t .`
- Eval: put the contest pack into `pack/`, then `python eval/run_eval.py --pack pack` (add `--llm` to let the LLM help).
- Container: `docker build -t ndr-rescue . && docker run -p 8080:8080 --env-file .env ndr-rescue`

## How the live site is hosted

| Part | Where | Plan |
|---|---|---|
| Service (this container) | Render, Singapore | free |
| Database | Supabase PostgreSQL, Mumbai | free |
| Keep-awake check every 5 minutes | UptimeRobot | free |
| LLM | Claude Haiku through the Anthropic API | pay per use, a fraction of a paisa per chat |

The free host sleeps after 15 minutes without a visitor, which is why the monitor pings it. It has no scheduler, so the clock runs inside the service (`INTERNAL_CLOCK=1`).

## AI usage log

I built this with AI doing almost all of the typing. My part was to set the scope and the limits, to make the calls on cost and hosting, and to do the account and deploy work. The working notes are in `ai/`, one folder per piece.

**How the build ran**

1. I worked with one AI session (Claude) as the planner. For each piece it wrote a spec (`ai/<piece>/SPEC.md`) and a script of pass/fail checks (`check.py`) before any code existed.
2. A coding agent (Claude Sonnet in Claude Code) wrote the code and the unit tests from the spec.
3. A third agent (Claude Opus) that had not seen the coder's reasoning reviewed the piece against the spec and tried to break it. Its verdict is in `VERDICT.md`, and the verdicts of failed rounds are kept next to it. A piece was committed only after a PASS. The Dockerfile is the one file written outside this loop.
4. Before the last pieces I had the whole design reviewed by another model. It raised 20 points, and they shaped the hardening pieces that followed.

**Where AI helped**

- Writing code and tests fast: about 3,550 lines of service code and 3,400 lines of tests in one day. The commit history shows it.
- Measuring the sandbox instead of trusting the docs: `scripts/probe_tms.py` recorded the real rate limit, the random server errors and the lost answers. The TMS client was written against those recordings.
- Reviews that found real faults before they shipped, see below.

**Where the AI's work was checked, and what was wrong**

| What the AI got wrong | How it was caught | Fix |
|---|---|---|
| An address or a spaced phone number inside an unclear message could reach the LLM | independent review of the LLM piece | mask first, and when the masked text could still hold an address, do not ask the LLM |
| "phone band tha, whatsapp karo" was read as STOP | independent review | three levels: a sure stop, a possible stop (ask), not a stop |
| "is it done" counted as a yes, because filler words were dropped | independent review | closed lists of yes and no phrases |
| "cancel mat karo" followed by "Yes, correct" wrote a return | independent review, then reproduced by the check script of the next piece | "do not cancel" can never mean return, and a yes only confirms a question that is open |
| The fix for that made "Cancel. Nahi chahiye" stop counting as a return, and four attempts to repair it by word position each opened a new gap ("cancel na kijiye", "Cancel? Nahi karna", "Cancel? Nahi bhejo") | independent review, round after round | the position patterns were thrown away for one rule: a cancel word plus any "no" that is not part of "I don't want it" means do not guess, ask |
| A smoke test said "FAIL" for the prepaid flow | reading the answer of the TMS | the test looked at the wrong field; the service was right |

Every number in this README comes from a run, not from the AI's say-so: the 300 pack samples, 8 scripted flows and a replay of the Plum samples on the live site against the real sandbox.

**Where I did not use AI**

- Money and accounts. The first hosting plan would have cost about Rs 1,250 to 1,700 until the end of January. I rejected it and asked for a free route. The accounts (GitHub, Supabase, Render, the monitor, the LLM key) were created by me by hand in the web consoles, and the deploy clicks were mine.

**What the LLM does inside the product**

Very little, on purpose. Rules handle most messages. Claude Haiku is asked only when the rules are unsure, it sees masked text only, it can only pick from a fixed list of intents, and it never writes to the customer.

## Repo map

| Path | What is in it |
|---|---|
| `app/` | the service: web layer, agent, rules, templates, TMS client, database, clock |
| `tests/` | unit tests and a fake TMS that misbehaves on request (lost answers, 429, 500) |
| `eval/run_eval.py` | replays the 300 pack samples and prints accuracy and cost |
| `scripts/probe_tms.py`, `fixtures/` | how I measured what the TMS sandbox really does, and the recorded answers |
| `ai/` | the working notes of the AI-assisted build: for every piece the spec I gave, the checks it had to pass, and the verdict of an independent review |
| `docs/discovery.md` | what the pack and the sandbox told me before I built |

## Known limits

- One process and one database connection. It cannot run as two copies yet.
- The free host may restart or sleep. No data is lost, but an answer can take about a minute after a sleep.
- Take over by the desk works for chat only. There is no phone call.
- Tamil texts were not reviewed by a native speaker.
- Word lists never cover every wording. When the service is not sure, it asks again or hands the chat to the desk. It does not guess a write.
- A message with a cancel word and a "no" outside "I don't want it" is never taken as a return request. So a real return such as "cancel, I am not at home" is asked once more before anything happens.
