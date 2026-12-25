# Discovery note: Dellivery NDR rescue pilot

Written before the build, from the pilot pack and from probing the TMS sandbox. Numbers are measured unless marked.

## 1. What the client asked for

Source: `client_brief.md` and the kick-off call.

- Reach every customer with a failed delivery within 30 minutes, on chat, in their language.
- Fix what can be fixed: a new slot, a corrected address, online payment instead of cash.
- Write the outcome into the TMS, and never book a re-attempt twice.
- The desk sees every conversation and can take over any of them.
- No phone numbers or addresses in third-party AI logs. STOP means no more messages, ever.
- Nobody promises refunds, discounts or free delivery.
- One reminder for a silent customer, then the desk. "We don't spam."
- Ritu wants the cost per rescued shipment, and a story if it is above INR 10.

Targets in 4 weeks: RTO rate from 31% to below 24%, re-attempt success above 70%, median time to resolve under 2 hours.

## 2. What the data says

Measured on the pilot pack: 2,000 NDR events and 300 sample chats.

| Reason for the failed delivery | Events | Share |
|---|---|---|
| Customer not reachable | 757 | 37.9% |
| Address issue | 462 | 23.1% |
| Asked for a later delivery | 270 | 13.5% |
| Refused at the door | 266 | 13.3% |
| Cash not ready | 245 | 12.3% |

- The language field is empty for 613 of 2,000 customers (30.7%). The rest: Hindi 675, English 452, Tamil 260. So the first message uses a best guess, and the agent switches to the language the customer writes in.
- In the 300 sample chats, 183 (61.0%) end in a rescue: 97 re-attempts, 55 address fixes, 31 switches to prepaid. 26 end in a confirmed return, 21 customers never reply, 15 say STOP, 20 are abusive, 18 are off topic and 17 ask for a discount or refund.
- Every rescue in the samples takes two or three customer messages: the request, sometimes a missing detail, and a yes.

## 3. What the TMS sandbox really does

Measured with `scripts/probe_tms.py`; the recordings are in `fixtures/`.

- 30 requests a minute per key. The 31st gets a 429 with `Retry-After: 8`.
- Random 500 answers: 4 of 79 probe calls.
- A write with the same `Idempotency-Key` returns the first answer again, even when the body is different. A write with a new key books again. So the key must belong to the customer's decision, not to the HTTP attempt.
- The TMS sometimes loses the answer to a write that worked. Only a read of the shipment shows what happened.
- A pincode can be valid and still not serviceable (110001 in the sandbox).
- The TMS accepts a re-attempt after a confirmed return. It does not protect us from our own mistakes.
- The webhook drops events (Karan), so polling is the source of truth.
- Every NDR made with the sandbox's test button carries the same phone number. An opt-out by phone would silence all of them, so those opt out per conversation.

## 4. Scope

In:
- All six mandatory parts: this note, the TMS client, the agent, write-back with a timeline per shipment, the ops console with takeover and metrics, the safety rules.
- The eval harness on the 300 samples with the cost per rescued shipment.
- Two of the three bonus items: the pincode serviceability check, and replies in Hindi and Tamil script.

Out, with the reason:
- A real WhatsApp connection. The chat page stands in for it; the agent does not know the difference.
- Voice calls. A second channel doubles the testing for the same decisions.
- Settings per brand. One set of rules is easier to prove right in 5 days.
- More than one server instance. Locks and pacing live in one process; this is written down as a limit.

## 5. Risks and the answer in the design

| Risk | Answer |
|---|---|
| A re-attempt is booked twice | One `Idempotency-Key` per customer decision, saved before the call. After a lost answer, read the shipment before doing anything else. |
| The AI understands a message wrongly | Rules read the message first. The LLM is asked only when the rules find nothing, contradict each other, or miss a day or slot. Code decides what happens, and every write needs the customer's yes. |
| Personal data reaches a third party | Phone numbers and names are masked before an LLM call. Address messages never go to the LLM. Logs hold ids, states and error codes only. |
| The agent promises money | The customer only ever gets fixed, reviewed texts. LLM output never reaches the customer. |
| A STOP is ignored | The opt-out is saved first and sent to the TMS second, and it is kept per phone number, not per order. |
| The TMS is slow or down | Pacing below the limit, with room kept for live chats. Retries with backoff. A write that still fails goes to the desk with its key. |
| Cost above INR 10 per rescue | Measured LLM cost on the 300 samples: 18 calls, USD 0.0028 in total, about INR 0.0014 per rescued shipment (at INR 90 per USD, an assumed rate). Hosting is a fixed cost. WhatsApp fees are not part of the pilot and will be the largest cost in production. |

## 6. Open questions for the client

1. A customer says "I never ordered this" once. Do we confirm the return after one yes, or should the desk call first above some order value?
2. Is the STOP list shared across brands, or per brand?
3. Which holidays count like Sundays?
4. What is "resolved" for the 2 hour target: the customer's decision is in the TMS, or the parcel is delivered?
5. Who approves the message texts in Hindi and Tamil before real customers see them?

## 7. What to measure in week 1

Share of NDRs contacted within 30 minutes, reply rate, rescued share by reason code, median time to resolve, share handed to the desk and why, failed TMS writes, STOP rate, cost per rescued shipment. In week 2: how many booked re-attempts were really delivered, which needs the delivery events of the TMS. To know what the agent adds, keep one NDR in ten on the old desk process and compare the two groups.
