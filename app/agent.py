"""The conversation agent: it decides what to do, keeps the state and writes to the TMS."""

import datetime
import json
import logging
import secrets
import threading
import uuid

from app import dates, db, llm, pii, replies
from app.tms_client import TmsError
from app.understand import answer_part, keeps_order, may_confirm, time_parts, understand

logger = logging.getLogger("agent")
logging.getLogger("tms").addFilter(pii.HidePincodeFilter())

DEFAULT_SETTINGS = {
    "reminder_after_seconds": 1800, "handoff_after_seconds": 3600,
    "ops_contact": "support@dellivery.example", "max_unclear": 2, "api_keys": (),
}
SILENT_STATES = ("opted_out", "closed", "needs_human", "human")
OUTCOMES = {"reattempt": "reattempt", "address": "address_update", "prepaid": "prepaid", "rto": "rto"}
DAY_NAMES = ("day_offset", "weekday", "day_of_month")
TIME_NAMES = DAY_NAMES + ("slot",)
DEFAULT_SLOT = "evening"
# The messages that ask for a yes. Any other answer to the customer closes the question.
CONFIRM_QUESTIONS = ("confirm_reattempt", "date_alternative", "confirm_address", "confirm_prepaid",
                     "confirm_prepaid_no_amount", "confirm_rto")
# A confirmed write that is still pending after this long belongs to a process that died.
INTERRUPTED_AFTER_SECONDS = 120


class NdrNotFound(Exception):
    """The TMS has no NDR for this AWB."""


class ConversationNotFound(Exception):
    """No conversation has this id."""


def _pending(row):
    """Return the action that waits for more details or for a yes, or None."""
    return json.loads(row["pending"] or "null")


def _phone_hash(tenant, item):
    """Return the hash that opt-outs are matched by, or "" when this NDR has no phone of its own."""
    phone = (item.get("customer") or {}).get("phone") or ""
    # Every NDR of the sandbox test endpoint (NDRS...) carries the same phone number. Matching on it
    # would let one STOP silence all later test customers, so it counts for that conversation only.
    if item["ndr_id"].startswith("NDRS") or not any(character.isdigit() for character in phone):
        return ""
    return pii.hash_phone(phone, tenant)


def _add_time(draft, found):
    """Put the day and the slot that a message names into a re-attempt draft."""
    today = found["today"]
    named = dates.asked_day(found["day_offset"], found["weekday"], found["day_of_month"], today)
    if named is not None:
        # Stored as a date: "tomorrow" must not move when the slot arrives after midnight.
        draft["date"] = named.isoformat()
    if found["slot"] is not None:
        draft["slot"] = found["slot"]


def _filled_time(parts, answer):
    """Return day and slot of the rules, with those of the LLM only where the rules found nothing."""
    filled = {name: parts[name] for name in TIME_NAMES}
    if all(parts[name] is None for name in DAY_NAMES):
        filled.update({name: answer[name] for name in DAY_NAMES})
    if parts["slot"] is None:
        filled["slot"] = answer["slot"]
    return filled


def _weighed_opinion(found, answer, kind, text):
    """Combine the answer of the LLM with rules that found nothing or contradict each other."""
    parts = time_parts(text)
    opinion = dict(found, intent=answer["intent"], **_filled_time(parts, answer))
    # One wrong "yes" of the model must not be enough for a write.
    if answer["intent"] == "yes":
        if found["conflict"] or not may_confirm(text) or any(value is not None for value in parts.values()):
            opinion["intent"] = "unclear"
        elif any(answer[name] is not None for name in TIME_NAMES):
            opinion["intent"] = "reattempt"
    # "Do not cancel" must not leave a return waiting, or a later "ok" would confirm it.
    if found["conflict"] and opinion["intent"] == "unclear" and kind is not None:
        opinion["intent"] = "no"
    return opinion


class Agent:
    """One agent serves all conversations. Every rule about money, law or the TMS is here as plain code."""

    def __init__(self, database, tms_for_key, now=None, classify=None, settings=None):
        """Keep the collaborators and create the tables. `classify` is the LLM helper, or None for rules alone.

        This build accepts sandbox keys in requests, so it stores them to write back after a restart.
        A production build would read the key of each tenant from a secret store.
        """
        self.database = database
        self.tms_for_key = tms_for_key
        self.now = now if now is not None else dates.utc_now
        self.classify = classify
        self.settings = dict(DEFAULT_SETTINGS, **(settings or {}))
        self._api_keys = {pii.tenant_id(api_key): api_key for api_key in self.settings["api_keys"]}
        self._locks = {}
        self._locks_lock = threading.Lock()
        self._start_lock = threading.Lock()
        database.create_schema()

    def _lock_for(self, conversation_id):
        """Return the one lock of a conversation, so its messages are handled one at a time."""
        with self._locks_lock:
            return self._locks.setdefault(conversation_id, threading.Lock())

    def _timestamp(self):
        """Return the time as ISO-8601 UTC text, which sorts in time order."""
        return self.now().astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")

    def _moment_before(self, seconds):
        """Return the time that many seconds ago, in the same text form."""
        moment = self.now() - datetime.timedelta(seconds=seconds)
        return moment.astimezone(datetime.timezone.utc).isoformat(timespec="microseconds")

    def _row(self, conversation_id):
        """Read one conversation or raise ConversationNotFound."""
        row = self.database.one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        if row is None:
            raise ConversationNotFound(conversation_id)
        return row

    def _update(self, row, **fields):
        """Save changed columns, in the database and in the row we hold."""
        fields["updated_at"] = self._timestamp()
        db.update_conversation(self.database, row["id"], fields)
        row.update(fields)

    def _message(self, row, sender, text):
        """Store one message of the conversation."""
        db.append_numbered(self.database, "messages", row["id"], {"sender": sender, "text": text, "at": self._timestamp()})
        self._update(row)

    def _event(self, row, kind, detail=""):
        """Record one step of the shipment timeline. Details never hold message text."""
        db.append_numbered(self.database, "events", row["id"], {"kind": kind, "detail": detail, "at": self._timestamp()})
        # A detail can be an Idempotency-Key, which starts with the id.
        name = pii.log_id(row["id"])
        logger.info("conversation %s %s %s state %s", name, kind, detail.replace(row["id"], name), row["state"])

    def _say(self, row, key, **values):
        """Send one template in the language of the conversation and return it as the reply list."""
        text = replies.render(key, row["language"], **values)
        # Closed before the message and opened after it, so a failure in between never leaves a question open.
        if key != "reminder":
            self._set_confirm_open(row, False)
        self._message(row, "agent", text)
        self._event(row, "AGENT_MESSAGE", key)
        if key in CONFIRM_QUESTIONS:
            self._set_confirm_open(row, True)
        return [{"text": text}]

    def _set_confirm_open(self, row, is_open):
        """Note on the pending action whether a yes may confirm it now."""
        pending = _pending(row)
        if pending and pending.get("confirm_open", False) != is_open:
            self._update(row, pending=json.dumps(dict(pending, confirm_open=is_open)))

    def _client(self, row):
        """Return the TMS client of the tenant, or fail like an unreachable TMS when we have no key."""
        api_key = self._api_keys.get(row["tenant"]) or db.tenant_key(self.database, row["tenant"])
        if api_key is None:
            raise TmsError("no API key is loaded for this tenant", retryable=True)
        return self.tms_for_key(api_key)

    def start(self, awb, tms_api_key):
        """Open the conversation of one NDR and send the opener, but never twice."""
        item = self.tms_for_key(tms_api_key).get_ndr(awb)
        if item is None:
            raise NdrNotFound(awb)
        started = self.start_with_ndr(item, tms_api_key)
        return {"conversation_id": started["conversation_id"], "messages": started["messages"]}

    def start_with_ndr(self, ndr, tms_api_key):
        """Do what start does for an NDR item the caller already has, which saves a TMS call.

        `created` is true only when this call made the conversation.
        """
        tenant = pii.tenant_id(tms_api_key)
        self._api_keys[tenant] = tms_api_key
        db.save_tenant_key(self.database, tenant, tms_api_key, self._timestamp())
        with self._start_lock:
            row = db.find_conversation(self.database, tenant, ndr["ndr_id"])
            if row is None:
                return dict(self._create(tenant, ndr), created=True)
            self._send_missing_opener(row["id"], ndr)
            messages = db.agent_messages(self.database, row["id"])
            return {"conversation_id": row["id"], "messages": messages, "created": False}

    def _create(self, tenant, item):
        """Store a new conversation and send the opener unless the customer opted out."""
        customer = item.get("customer") or {}
        address = item.get("address") or {}
        phone_hash = _phone_hash(tenant, item)
        opted_out = db.is_opted_out(self.database, phone_hash)
        conversation_id = "c" + secrets.token_hex(8)
        moment = self._timestamp()
        language = replies.language_for(customer.get("preferred_language"), address.get("city"))
        db.insert(self.database, "conversations", {
            "id": conversation_id, "tenant": tenant, "ndr_id": item["ndr_id"], "awb": item["awb"],
            "brand": item["brand"], "reason_code": item["reason_code"], "language": language,
            "state": "opted_out" if opted_out else "open",
            "customer_name": (customer.get("name") or "").strip(), "phone_hash": phone_hash,
            "amount": item.get("cod_amount"), "decision_number": 0, "unclear_count": 0,
            "attempted_at": item.get("attempted_at"), "created_at": moment, "updated_at": moment})
        row = self._row(conversation_id)
        self._event(row, "NDR_RECEIVED", item["reason_code"])
        messages = [] if opted_out else self._send_opener(row, item)
        return {"conversation_id": conversation_id, "messages": messages}

    def _send_opener(self, row, item):
        """Send the first message of a conversation."""
        items = item.get("items") or [{}]
        return self._say(row, replies.opener_key(row["reason_code"]), name=row["customer_name"],
                         brand=row["brand"], item=items[0].get("name") or "order", amount=row["amount"])

    def _send_missing_opener(self, conversation_id, item):
        """Send the opener that a crash swallowed, between storing the conversation and sending it."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            if row["state"] != "open" or db.last_message(self.database, conversation_id) is not None:
                return
            if not db.is_opted_out(self.database, row["phone_hash"]):
                self._send_opener(row, item)

    def receive(self, conversation_id, text):
        """Handle one customer message and return the replies."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            self._message(row, "customer", text)
            self._event(row, "CUSTOMER_MESSAGE")
            return {"messages": self._answer(row, text)}

    def _answer(self, row, text):
        """Apply the rules of the state first, then act on what the message means."""
        found = understand(text)
        state = row["state"]
        if state == "opted_out":
            self._pass_on_stop(row, found)
            return []
        opted_out_elsewhere = db.is_opted_out(self.database, row["phone_hash"])
        # STOP counts in every state, also when we would otherwise stay silent.
        if found["intent"] == "opt_out":
            return self._opt_out(row, found, state not in SILENT_STATES and not opted_out_elsewhere)
        if opted_out_elsewhere:
            self._update(row, state="opted_out", pending=None)
            return []
        answered = found
        if state not in SILENT_STATES and state != "resolved" and found["intent"] != "stop_maybe":
            answered = self._read_answer(row, found, text)
        if answered is found:  # not the answer to one of our address questions
            answered = self._second_opinion(row, found, text)
        # The LLM may see a STOP that the rules missed, so it counts in silent states too.
        if answered["intent"] == "opt_out":
            return self._opt_out(row, answered, state not in SILENT_STATES)
        # "Do not cancel" takes a waiting return back, in every state and whatever the LLM said.
        if keeps_order(text) and (_pending(row) or {}).get("kind") == "rto":
            return self._withdraw_return(row, answered)
        if state in SILENT_STATES:
            return []
        # It only sounds like a STOP: ask, and leave the state, the pending action and the counters as they are.
        if answered["intent"] == "stop_maybe":
            self._understood(row, answered)
            return self._say(row, "stop_hint")
        if state == "resolved":
            # A repeated yes only echoes the confirmation, so the booking stays finished.
            if answered["intent"] == "yes":
                return []
            self._update(row, state="needs_human")
            self._event(row, "HANDED_TO_OPS", "after_resolved")
            return self._say(row, "handoff")
        return self._act(row, answered)

    def _withdraw_return(self, row, found):
        """Drop a waiting or failed return. Where the desk is in charge, only the timeline says so."""
        self._withdraw_write(row)
        if row["state"] in SILENT_STATES:
            self._update(row, pending=None)
            self._event(row, "RETURN_WITHDRAWN")
            return []
        # One write, so that no crash can leave a state that awaits a yes with nothing pending.
        self._update(row, state="open", pending=None, unclear_count=0)
        self._understood(row, dict(found, intent="no"))
        return self._say(row, "ask_again")

    def _pass_on_stop(self, row, found):
        """Tell the TMS of a STOP in a conversation that was silent already, once, without a reply."""
        if found["intent"] != "opt_out" or db.has_write(self.database, row["id"], "opt_out"):
            return
        self._understood(row, found)
        self._send_opt_out(row, self._begin_write(row, "opt_out", {}))

    def _lacks_day_or_slot(self, row, found):
        """Tell whether a re-attempt request still misses a day or a slot after this message."""
        if found["intent"] != "reattempt" or row["state"] not in ("open", "awaiting_confirmation"):
            return False
        draft = self._draft(row, "reattempt")
        _add_time(draft, dict(found, today=dates.india_date(self.now())))
        return "date" not in draft or "slot" not in draft

    def _second_opinion(self, row, found, text):
        """Ask the LLM when the rules found nothing, contradict each other or miss a day or slot.

        Address text never goes there.
        """
        doubtful = found["intent"] == "unclear" or found["conflict"]
        if self.classify is None or not (doubtful or self._lacks_day_or_slot(row, found)):
            return found
        # The opener of this reason asks for the address, so any message may be one, in any words.
        if row["reason_code"] == "ADDRESS_ISSUE":
            return found
        pending = _pending(row)
        kind = pending["kind"] if pending else None
        masked = pii.mask(text, names=[row["customer_name"]])
        if found["intent"] == "address" or kind == "address" or llm.may_hold_address_or_phone(masked):
            return found
        answer = self._ask_llm(row, masked, kind)
        if answer is None:
            return found
        # A stop_maybe stays one unless the LLM names a wish. Its yes or no confirms nothing.
        if found["intent"] == "stop_maybe" and answer["intent"] in ("unclear", "yes", "no"):
            return found
        if doubtful:
            return _weighed_opinion(found, answer, kind, text)
        # The rules are sure of the wish, so the LLM may only add what they did not find.
        if answer["intent"] != "reattempt":
            return found
        return dict(found, **_filled_time(found, answer))

    def _ask_llm(self, row, masked, kind):
        """Make one LLM call, record it and return the answer, or None when it failed."""
        context = {"reason_code": row["reason_code"], "state": row["state"], "pending_kind": kind}
        try:
            answer = self.classify(masked, context)
        except Exception as error:  # any failure of the LLM leaves the decision to the rules
            logger.warning("classifier raised %s", type(error).__name__)
            answer = None
        self._record_llm_call(row, answer)
        return answer

    def _record_llm_call(self, row, answer):
        """Keep the intent, the tokens and the cost of one LLM call, for the metrics and the timeline."""
        used = answer or {"intent": "failed", "input_tokens": 0, "output_tokens": 0}
        db.insert(self.database, "llm_calls", {
            "id": uuid.uuid4().hex, "conversation_id": row["id"], "intent": used["intent"],
            "input_tokens": used["input_tokens"], "output_tokens": used["output_tokens"],
            "cost_usd": llm.cost_usd(used["input_tokens"], used["output_tokens"]), "at": self._timestamp()})
        self._event(row, "LLM_USED", used["intent"])

    def _read_answer(self, row, found, text):
        """Read the message after a question for one address part as that part, if it says nothing else."""
        pending = _pending(row)
        asked = pending.pop("asked", None) if pending else None
        if asked is None:
            return found
        # The question counts for one message only.
        self._update(row, pending=db.pending_text(row["pending"], pending))
        if found[asked] is not None or found["intent"] not in ("address", "unclear"):
            return found
        if found["pincode"] not in (None, pending.get("pincode")):
            return found  # A new pincode is a correction, not the answer.
        value = answer_part(asked, text)
        if value is None:
            return found
        answer = dict(found, intent="address", line1=None, landmark=None)
        answer[asked] = value
        return answer

    def _understood(self, row, found):
        """Record the intent and switch to the language of the message."""
        # "ok" is typed in any language, so a yes or a no never switches the language.
        if found["language"] and found["intent"] not in ("yes", "no"):
            self._update(row, language=found["language"])
        self._event(row, "UNDERSTOOD", found["intent"])

    def _act(self, row, found):
        """Carry out one intent in an open conversation."""
        self._understood(row, found)
        intent = found["intent"]
        awaiting = row["state"] == "awaiting_confirmation"
        if intent == "unclear" or (intent in ("yes", "no") and not awaiting):
            return self._redirect(row)
        self._update(row, unclear_count=0)
        if intent == "yes":
            pending = _pending(row)
            # A yes after a hint or another text may answer that text, so we ask once more.
            if not pending.get("confirm_open"):
                return self._ask_to_confirm(row, pending)
            return self._execute(row, pending)
        if intent == "no":
            self._withdraw_write(row)
            self._update(row, state="open", pending=db.only_sent(row["pending"]))
            return self._say(row, "ask_again")
        if intent == "abusive":
            self._update(row, state="closed", outcome="closed_abuse", pending=db.only_sent(row["pending"]))
            self._event(row, "CLOSED", "abuse")
            return self._say(row, "closing_abuse", ops_contact=self.settings["ops_contact"])
        if intent == "promise_request":
            self._update(row, state="open")
            return self._say(row, "no_promise")
        if intent == "reattempt":
            return self._reattempt(row, found)
        if intent == "address":
            return self._address(row, found)
        # What is left is prepaid or rto, which need nothing but a yes.
        return self._ask_to_confirm(row, {"kind": intent})

    def _redirect(self, row):
        """Steer back to the delivery or the open question, and give up after too many such messages in a row."""
        count = row["unclear_count"] + 1
        self._update(row, unclear_count=count)
        if count > self.settings["max_unclear"]:
            return self._hand_to_ops(row, "not_understood")
        if row["state"] == "awaiting_confirmation":
            return self._ask_to_confirm(row, _pending(row))
        return self._say(row, "redirect")

    def _ask_to_confirm(self, row, pending):
        """Keep the action as pending and send its question, which opens it for a yes."""
        kind = pending["kind"]
        key, values = "confirm_" + kind, {}
        if kind == "reattempt":
            # Time may have passed since the day was chosen, so the slot may be gone.
            wanted = datetime.date.fromisoformat(pending["date"])
            day = dates.bookable_day(wanted, pending["slot"], self.now())
            if day != wanted:
                key = "date_alternative"
            pending["date"] = day.isoformat()
            values = replies.booking_values(day, pending["slot"], row["language"])
        elif kind == "address":
            values = {part: pending[part] for part in ("line1", "landmark", "pincode")}
        elif kind == "prepaid":
            values = {"amount": row["amount"]}
        self._update(row, state="awaiting_confirmation", pending=db.pending_text(row["pending"], pending))
        return self._say(row, key, **values)

    def _hand_to_ops(self, row, why):
        """Tell the customer that the desk takes over and stop acting."""
        self._update(row, state="needs_human", outcome="handed_to_ops", pending=db.only_sent(row["pending"]))
        self._event(row, "HANDED_TO_OPS", why)
        return self._say(row, "handoff")

    def _draft(self, row, kind):
        """Return the pending action of this kind, so that details from two messages add up."""
        pending = _pending(row)
        if pending and pending["kind"] == kind:
            return pending
        return {"kind": kind}

    def _withdraw_write(self, row):
        """After a no, an earlier confirmed write that did not finish must not be carried out later."""
        pending = _pending(row)
        if pending and "key" in pending and db.write_status(self.database, pending["key"]) != "done":
            db.set_write_status(self.database, pending["key"], "withdrawn", self._timestamp())

    def _reattempt(self, row, found):
        """Propose a day and a slot and ask the customer to confirm them."""
        draft = self._draft(row, "reattempt")
        today = dates.india_date(self.now())
        _add_time(draft, dict(found, today=today))
        # Always a full proposal: a question such as "which slot?" would waste the customer's next yes.
        draft.setdefault("date", today.isoformat())
        draft.setdefault("slot", DEFAULT_SLOT)
        return self._ask_to_confirm(row, draft)

    def _address(self, row, found):
        """Collect the address parts, check the pincode, then ask the customer to confirm."""
        draft = self._draft(row, "address")
        for part in ("line1", "landmark", "pincode"):
            if found[part] is not None:
                draft[part] = found[part]
        pincode = draft.get("pincode")
        problem = None
        if pincode is not None and len(pincode) != 6:
            problem = "pincode_invalid"
        elif pincode is not None:
            try:
                if not self._client(row).check_pincode(pincode)["serviceable"]:
                    problem = "pincode_not_serviceable"
            except TmsError as error:
                self._update(row, state="needs_human", pending=db.pending_text(row["pending"], draft))
                self._event(row, "HANDED_TO_OPS", "pincode_check_failed %s" % error.status)
                return self._say(row, "write_failed")
        if problem:
            del draft["pincode"]
        asked = "pincode" if problem else replies.asked_part(draft)
        if asked:
            draft["asked"] = asked
        self._update(row, state="open", pending=db.pending_text(row["pending"], draft))
        if problem:
            return self._say(row, problem, pincode=pincode)
        question = replies.address_question(draft)
        if question:
            return self._say(row, question)
        return self._ask_to_confirm(row, draft)

    def _begin_write(self, row, kind, action):
        """Give the decision one Idempotency-Key, kept across a crash, and record it before the TMS is called."""
        key = action.get("key")
        if key is None:
            number = row["decision_number"] + 1
            key = action["key"] = "%s:%d" % (row["id"], number)
            # One statement, so a restart never finds the number raised and the key lost.
            pending = row["pending"] if kind == "opt_out" else json.dumps(action)
            self._update(row, decision_number=number, pending=pending)
        db.add_write(self.database, key, row["id"], kind, json.dumps(action), self._timestamp())
        return key

    def _finish_write(self, row, key, error=None):
        """Mark a write as done or failed and put it on the timeline."""
        status = "done" if error is None else "failed"
        db.set_write_status(self.database, key, status, self._timestamp())
        detail = key if error is None else "%s %s %s" % (key, error.status, error.code)
        self._event(row, "TMS_WRITE_OK" if error is None else "TMS_WRITE_FAILED", detail)

    def _call_tms(self, row, pending, key):
        """Make the one TMS call that belongs to this kind of action."""
        client = self._client(row)
        awb = row["awb"]
        if pending["kind"] == "reattempt":
            client.schedule_reattempt(awb, pending["date"], pending["slot"], "Chosen by the customer on chat", key)
        elif pending["kind"] == "address":
            client.update_address(awb, pending["line1"], pending["landmark"], None, pending["pincode"], key)
        elif pending["kind"] == "prepaid":
            client.set_prepaid(awb, key)
        else:
            client.confirm_rto(awb, "customer_declined", key)

    def _execute(self, row, pending):
        """Carry out the confirmed action."""
        kind = pending["kind"]
        if kind == "reattempt" and "key" not in pending:
            # Time passed since the question, so the slot may be gone. A sent key keeps its payload.
            wanted = datetime.date.fromisoformat(pending["date"])
            day = dates.bookable_day(wanted, pending["slot"], self.now())
            if day != wanted:
                return self._ask_to_confirm(row, pending)
        key = self._begin_write(row, kind, pending)
        try:
            self._call_tms(row, pending, key)
        except TmsError as error:
            self._finish_write(row, key, error)
            return self._after_failed_write(row, pending, error)
        return self._complete(row, pending, key)

    def _complete(self, row, pending, key):
        """Record a successful write, finish the conversation and tell the customer."""
        kind = pending["kind"]
        self._finish_write(row, key)
        self._update(row, state="resolved", outcome=OUTCOMES[kind], pending=None, resolved_at=self._timestamp())
        return self._say(row, "done_" + kind, **replies.done_values(pending, row["language"]))

    def retry_write(self, conversation_id):
        """Carry out a confirmed action that did not finish again, with the same key."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            if row["state"] in ("needs_human", "awaiting_confirmation"):
                self._carry_out_again(row)
            return {"state": row["state"]}

    def _carry_out_again(self, row):
        """Send the pending action once more. Unless it succeeds, the conversation stays as it is.

        Returns the error of the TMS when the call failed, else None.
        """
        pending = _pending(row)
        if not pending or "key" not in pending or db.is_opted_out(self.database, row["phone_hash"]):
            return
        key = pending["key"]
        if db.write_status(self.database, key) == "withdrawn":
            return
        try:
            self._call_tms(row, pending, key)
        except TmsError as error:
            # After a retryable error the row stays as it was, so a later tick can try again.
            if not error.retryable:
                self._finish_write(row, key, error)
            return error
        self._complete(row, pending, key)
        return None

    def _after_failed_write(self, row, pending, error):
        """Choose the next step after a refused or failed write."""
        if error.retryable:
            # The pending action stays, so that the desk can retry it with the same key.
            self._update(row, state="needs_human")
            return self._say(row, "write_failed")
        if error.code == "OPTED_OUT":
            self._record_opt_out(row)
            return []
        if pending["kind"] not in ("reattempt", "address"):
            return self._hand_to_ops(row, "write_refused")
        self._update(row, state="open", pending=None)
        if pending["kind"] == "reattempt":
            return self._say(row, "ask_day_and_slot")
        return self._say(row, "pincode_not_serviceable", pincode=pending["pincode"])

    def _record_opt_out(self, row):
        """Remember the phone and silence this conversation."""
        db.add_opt_out(self.database, row["phone_hash"], self._timestamp())
        self._update(row, state="opted_out", pending=None)
        self._event(row, "OPTED_OUT")

    def _opt_out(self, row, found, confirm):
        """Stop messaging first, then tell the TMS, so a TMS failure cannot undo the STOP."""
        self._understood(row, found)
        # Recorded before the state changes: after a crash in between, tick() finds the row.
        key = self._begin_write(row, "opt_out", {})
        self._silence(row)
        self._send_opt_out(row, key)
        if confirm:
            return self._say(row, "opt_out_confirm")
        return []

    def _silence(self, row):
        """Record the opt-out here and keep what the conversation had already achieved."""
        self._record_opt_out(row)
        # A rescued delivery stays counted as rescued when the customer stops later.
        if row["outcome"] is None:
            self._update(row, outcome="opt_out")

    def _send_opt_out(self, row, key):
        """Tell the TMS about a STOP. A failure stays on record, and tick() sends it again."""
        try:
            self._client(row).opt_out(row["awb"], key)
        except TmsError as error:
            self._finish_write(row, key, error)
            if not error.retryable:
                # Asking again cannot help, so tick() leaves it. The timeline holds the failure.
                db.set_write_status(self.database, key, "refused", self._timestamp())
        else:
            self._finish_write(row, key)

    def _repeat_opt_outs(self):
        """Send the opt-outs that the TMS does not have yet, and make sure we are silent too."""
        for write in db.unsent_opt_outs(self.database):
            with self._lock_for(write["conversation_id"]):
                row = self._row(write["conversation_id"])
                listed = not row["phone_hash"] or db.is_opted_out(self.database, row["phone_hash"])
                if row["state"] != "opted_out" or not listed:
                    self._silence(row)
                self._send_opt_out(row, write["idempotency_key"])

    def _finish_interrupted_writes(self):
        """Carry out what a customer confirmed just before the process died."""
        before = self._moment_before(INTERRUPTED_AFTER_SECONDS)
        for write in db.stale_writes(self.database, before):
            with self._lock_for(write["conversation_id"]):
                row = self._row(write["conversation_id"])
                pending = _pending(row) or {}
                if row["state"] != "awaiting_confirmation" or pending.get("key") != write["idempotency_key"]:
                    continue
                # A proposal sent after the yes needs a new yes. Our other messages ask nothing new.
                if db.asked_again(self.database, row["id"], write["updated_at"]):
                    continue
                error = self._carry_out_again(row)
                if error and not error.retryable:
                    self._give_up(row, error)

    def _give_up(self, row, error):
        """Nobody watches a write that tick repeats, so a refusal must not leave the customer waiting."""
        if error.code == "OPTED_OUT":
            self._record_opt_out(row)
        else:
            self._hand_to_ops(row, "write_refused")

    def tick(self):
        """Repeat unfinished writes, send the due reminders and hand silent conversations to the desk."""
        self._repeat_opt_outs()
        self._finish_interrupted_writes()
        counts = {"reminders": 0, "handed_to_ops": 0}
        # A first sieve only: nothing can be due before the shorter wait is over. _tick_one decides.
        shortest = min(self.settings["reminder_after_seconds"], self.settings["handoff_after_seconds"])
        for conversation_id in db.silent_conversations(self.database, self._moment_before(shortest)):
            with self._lock_for(conversation_id):
                done = self._tick_one(self._row(conversation_id))
            if done:
                counts[done] += 1
        return counts

    def _tick_one(self, row):
        """Handle the silence of one conversation and return what was done, or None."""
        if row["state"] not in ("open", "awaiting_confirmation") or db.is_opted_out(self.database, row["phone_hash"]):
            return None
        last = db.last_message(self.database, row["id"])
        if last is None or last["sender"] != "agent":
            return None
        silent_seconds = (self.now() - datetime.datetime.fromisoformat(last["at"])).total_seconds()
        if row["reminder_at"] is None:
            if silent_seconds < self.settings["reminder_after_seconds"]:
                return None
            self._update(row, reminder_at=self._timestamp())
            self._say(row, "reminder", name=row["customer_name"], brand=row["brand"])
            self._event(row, "REMINDER_SENT")
            return "reminders"
        # Counted from our last message: a reply after the reminder starts the waiting again.
        if silent_seconds < self.settings["handoff_after_seconds"]:
            return None
        self._update(row, state="needs_human", outcome="no_reply")
        self._event(row, "HANDED_TO_OPS", "no_reply")
        return "handed_to_ops"

    def take_over(self, conversation_id):
        """Let a person handle the conversation. The agent stays silent until hand_back."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            if row["state"] == "opted_out":
                return
            self._update(row, state="human", pending=db.only_sent(row["pending"]), unclear_count=0)
            self._event(row, "HUMAN_TAKEOVER")

    def hand_back(self, conversation_id):
        """Give a taken-over conversation back to the agent, in the state that fits its outcome."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            if row["state"] != "human":
                return
            state = "open"
            if row["outcome"] in OUTCOMES.values():
                state = "resolved"
            elif row["outcome"] == "closed_abuse":
                state = "closed"
            self._update(row, state=state)
            self._event(row, "HANDED_BACK")

    def fail_safe(self, conversation_id):
        """Hand a conversation to the desk after an internal error, and tell the customer."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            if row["state"] in SILENT_STATES or db.is_opted_out(self.database, row["phone_hash"]):
                return {"messages": []}
            # An outcome that is there already, such as a booking, stays counted.
            self._update(row, state="needs_human", outcome=row["outcome"] or "handed_to_ops",
                         pending=db.only_sent(row["pending"]))
            self._event(row, "HANDED_TO_OPS", "internal_error")
            return {"messages": self._say(row, "handoff")}

    def send_as_human(self, conversation_id, text):
        """Store a message of the desk, unless the customer told us to stop."""
        with self._lock_for(conversation_id):
            row = self._row(conversation_id)
            # The state too: a conversation without a phone hash is never on the opt-out list.
            if row["state"] == "opted_out" or db.is_opted_out(self.database, row["phone_hash"]):
                raise ValueError("this customer opted out of messages")
            # A yes after this text may answer it, so it cannot confirm the earlier question.
            self._set_confirm_open(row, False)
            self._message(row, "human", text)
            self._event(row, "HUMAN_MESSAGE")

    def conversation(self, conversation_id):
        """Return one conversation with its messages and timeline, for the desk."""
        row = self._row(conversation_id)
        return db.conversation_view(self.database, row, _pending(row))

    def list_conversations(self, state=None, reason_code=None, language=None, brand=None, limit=200, tenant=None):
        """Return the newest conversations first, filtered by the values that are given."""
        wanted = {"state": state, "reason_code": reason_code, "language": language, "brand": brand, "tenant": tenant}
        return db.newest_conversations(self.database, wanted, limit)
