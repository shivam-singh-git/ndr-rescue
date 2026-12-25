# Architecture

One small Python service. It talks to customers in a chat (the stand-in for WhatsApp), decides what the customer wants, asks for a yes, and only then writes to the TMS.

The rule that shaped everything: **the LLM proposes, code decides, templates speak.**

## Diagram

```mermaid
flowchart LR
    C[Customer<br/>chat page or test hooks] -->|message| W[Web layer<br/>app/web.py, app/pages.py]
    O[Ops desk<br/>console] --> W
    W --> A[Agent<br/>app/agent.py<br/>state machine]
    A --> U[Rules<br/>app/understand.py]
    A -.->|only when the rules are unsure,<br/>text masked first| L[Claude Haiku<br/>app/llm.py]
    A --> R[Templates in 4 languages<br/>app/replies.py]
    A --> T[TMS client<br/>app/tms_client.py]
    T -->|paced, retried,<br/>Idempotency-Key| S[(Dellivery TMS)]
    A --> D[(PostgreSQL<br/>app/db.py)]
    K[Clock<br/>app/clock.py] -->|every minute:<br/>tick and poll| A
    P[Poller<br/>app/poller.py] --> T
    K --> P
```

## What happens to one customer message

1. The web layer hands the text to `Agent.receive`. One lock per conversation makes sure two messages of the same chat are never handled at once.
2. `understand.py` reads the text with rules: intent (re-attempt, address, pay online, return, stop, yes, no, price or refund request, abuse, unclear), plus day, slot, address parts and pincode when they are there.
3. Only when the rules are unsure (unclear, two meanings at once, a possible STOP), the agent asks the LLM. Before that, `pii.mask` removes names, phone numbers, e-mail addresses and long numbers. If the masked text could still hold an address or a phone number, the LLM is not asked at all. In address conversations it is never asked.
4. The LLM may only pick one of the intents that the rules know. It writes no text for the customer, never decides an address, and never overrides a day or slot that the rules found.
5. The agent proposes one action and asks the customer to confirm it, with a template in the customer's language (English, Hinglish, Hindi, Tamil).
6. Only a clear yes to that open question leads to a write. The one exception is STOP: the opt-out is recorded at once.
7. Before the TMS call, the write is stored in `tms_writes` with its Idempotency-Key (`<conversation id>:<decision number>`). Then the call is made.
8. If the answer of the TMS is lost, the client reads the shipment to see whether the write arrived. If not, it tries again with the same key, so the TMS can never book twice.
9. If the write still fails, the conversation goes to the ops desk with a "Retry the TMS write" button. The customer is told that the team will take it from here.

## The clock

Every minute two jobs run:

- **tick**: one reminder after 30 minutes of silence, hand-over to the ops desk after 60 more minutes, and repair of a write that a crash left half done.
- **poll**: read the open NDRs of the pilot brands from the TMS and start a conversation for each new one.

On a host with a scheduler, the scheduler calls `/internal/tick` and `/internal/poll` with a token. On a host without one (the current live site), a thread inside the service does the same (`INTERNAL_CLOCK=1`).

## Data model

| Table | What one row is | Main columns |
|---|---|---|
| `conversations` | one NDR and its chat | id, tenant, ndr_id, awb, brand, reason_code, language, state, outcome, pending (the action waiting for a yes), phone_hash, decision_number, reminder_at, resolved_at |
| `messages` | one message of a chat | conversation_id, sequence, sender, text, at |
| `events` | one line of the shipment timeline | conversation_id, sequence, kind, detail, at |
| `tms_writes` | one write to the TMS | idempotency_key, conversation_id, kind, payload, status |
| `opt_outs` | one customer who said STOP | phone_hash |
| `tenant_keys` | the TMS key of one tenant | tenant (a short hash of the key), api_key |
| `llm_calls` | one LLM call, for the cost number | conversation_id, intent, input_tokens, output_tokens, cost_usd |

`conversations` has a unique key on (tenant, ndr_id), so one NDR can never get two chats.

Conversation states: `open`, `awaiting_confirmation`, `human` (the desk took over), `needs_human` (the agent gave up or a write failed), `resolved`, `closed`, `opted_out`.

## Where customer data goes

- Phone numbers are never stored. Only `sha256(tenant + last 10 digits)` is kept, to match an opt-out.
- The LLM gets masked text and three facts about the chat (reason code, state, what is waiting for a yes). No name, phone, address or AWB.
- Logs name a conversation by a hash and never hold message text. The TMS client hides the pincode in logged paths.
- Message text and addresses live only in our database and in the TMS.

## Trade-offs I chose

| Choice | Why | What it costs |
|---|---|---|
| Rules first, LLM second | The pilot has 5 reason codes and a handful of intents. Rules are free, fast and testable. | Odd wordings fall to the LLM or to "please say it again". Word lists need care in four languages. |
| Templates speak, the LLM never writes to the customer | The client forbids promises of refunds, discounts and free delivery. A template cannot make one. | Replies sound less personal. |
| A yes before every write | A wrong reschedule costs a delivery run and trust. | One more message per chat. |
| Unsure beats wrong: a cancel word plus a "no" is never read as a return by the rules | "Do not cancel" has too many wordings in four languages to list. Matching them by position failed four times in review. | Some real returns are asked once more. |
| Idempotency-Key stored before the call | The TMS sometimes loses the answer to a write that worked. | A little more code, one more table. |
| One process, one database connection | Simple to reason about: locks live in memory. | It cannot run as two copies. Scaling out needs row locks in the database. |
| Clock inside the service | The free host has no scheduler. | The service must stay awake, so a monitor pings it every 5 minutes. |
| TMS keys of tenants stored in the database | The clock must be able to write later for a chat that started through the test hooks. | A key at rest in plain text. In production this belongs in a secret store. |
| Free hosting (Render) and free PostgreSQL (Supabase) | The pilot costs nothing to run. | The host may restart or sleep, see the README. All data is in the database, so a restart loses nothing. |
| The chat page stands in for WhatsApp | The contest tests through two HTTP hooks. | Real WhatsApp adds delivery receipts, templates approved by Meta and a per-message fee (`MESSAGE_FEE_INR` puts that fee into the cost number). |

## Known gaps

- A database reconnect in the middle of a statement can show one timeline line twice. A TMS write cannot double, because of the key.
- The opt-out is matched by phone hash inside one tenant. NDRs made with the sandbox button all share one phone number, so those opt out per conversation.
- Tamil and Hindi texts were not reviewed by a native speaker.
- No per-brand settings beyond the list of pilot brands. No voice channel.
