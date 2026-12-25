# Points for the verifier of piece P4

The checks cannot judge these. Judge each one by reading the code and by trying things.

1. The code is plain and readable. A data engineer with one year of Python must be able to explain every function.
2. Nothing personal can reach the LLM: trace every path to `classify`. The text is masked first, an address message never goes there, and nothing but the masked text, the reason code, the state and the pending kind is in the request.
3. The LLM cannot cause a TMS write by itself. Its answer only replaces the intent, the day and the slot; every write still needs the customer's yes; the same date and pincode checks apply.
4. A wrong, slow or missing LLM never breaks a conversation: every failure falls back to the rules, and the timeout keeps a chat message from hanging.
5. The system prompt is clear, its examples are correct in all four languages, and it cannot be talked into another output by a customer message (the customer text is data, and the code validates the answer anyway).
6. No log line and no event detail holds the message text, the masked text, the answer text or the API key.
7. The cost numbers are right: tokens times price, summed, and INR per rescued shipment.
8. `eval/run_eval.py` judges outcomes by the same rules as `ai/p2/check.py`, and its numbers are honest (no sample is skipped silently).
9. The changes in the older files are only the ones the SPEC allows.
10. The unit tests are real tests and make no network call.
