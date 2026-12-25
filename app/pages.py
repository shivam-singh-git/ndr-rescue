"""The pages people see, rendered on the server: the customer's chat and the screen of the ops desk."""

import datetime
import hmac
import logging
import threading
import urllib.parse

import flask

from app import pii
from app.agent import ConversationNotFound
from app.metrics import RESCUED_OUTCOMES, compute_metrics
from app.tms_client import TmsError

logger = logging.getLogger("pages")

INDIA_TIME = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
MAX_CHAT_CHARACTERS = 1000
MAX_ROWS = 1000  # how many rows the list shows
ALL_ROWS = 10 ** 9  # read every conversation, so that search and the brand choices miss none
CLOSED_STATES = ("opted_out", "closed")
HEADERS = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'self'", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
REASONS = {"CUSTOMER_NOT_REACHABLE": "Could not reach customer", "ADDRESS_ISSUE": "Address problem",
           "FUTURE_DELIVERY_REQUESTED": "Asked for a later day", "CUSTOMER_REFUSED": "Refused at the door",
           "COD_NOT_READY": "No cash ready"}
LANGUAGES = {"en": "English", "hinglish": "Hinglish", "hi": "Hindi", "ta": "Tamil"}
STATES = {"open": "Open", "awaiting_confirmation": "Waiting for a yes", "resolved": "Resolved",
          "needs_human": "Needs the desk", "human": "With a person", "closed": "Closed", "opted_out": "Opted out"}
OUTCOMES = {"reattempt": "New delivery day", "address_update": "Address updated", "prepaid": "Paying online",
            "rto": "Returned to the seller", "handed_to_ops": "Handed to the desk", "no_reply": "No reply",
            "closed_abuse": "Closed for abuse", "opt_out": "Opted out"}
SENDERS = {"agent": "Agent", "customer": "Customer", "human": "Support team"}
EVENTS = {"NDR_RECEIVED": "Failed delivery received", "AGENT_MESSAGE": "The agent sent a message",
          "CUSTOMER_MESSAGE": "The customer wrote", "UNDERSTOOD": "The message was read as", "LLM_USED": "The LLM helped",
          "HANDED_TO_OPS": "Handed to the desk", "TMS_WRITE_OK": "The TMS accepted the change",
          "TMS_WRITE_FAILED": "The TMS did not accept the change", "OPTED_OUT": "The customer opted out",
          "CLOSED": "Conversation closed", "REMINDER_SENT": "Reminder sent", "HUMAN_TAKEOVER": "A person took over",
          "HANDED_BACK": "Handed back to the agent", "HUMAN_MESSAGE": "The support team wrote"}
NOTES = {"opted_out": "The message was not sent: this customer opted out of messages.",
         "not_with_desk": "The message was not sent: take over the conversation first.",
         "no_demo_key": "No test NDR was made: no demo TMS key is configured.",
         "key_refused": "No test NDR was made: the TMS refused the demo key.",
         "unreachable": "No test NDR was made: the TMS is not reachable, try again later.",
         "bad_values": "No test NDR was made: choose a reason and a language, and give a name."}
TEST_NDR_NOTES = {"NO_DEMO_KEY": "no_demo_key", "DEMO_KEY_REFUSED": "key_refused", "BAD_REQUEST": "bad_values"}


def _clock_time(text):
    """Show a stored UTC time as HH:MM in India."""
    return datetime.datetime.fromisoformat(text).astimezone(INDIA_TIME).strftime("%H:%M")


def _ago(text, now):
    """Say how long ago a stored time was."""
    minutes = int((now - datetime.datetime.fromisoformat(text)).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return "%d min ago" % minutes
    if minutes < 24 * 60:
        return "%d h ago" % (minutes // 60)
    return "%d d ago" % (minutes // (24 * 60))


def _messages(view):
    """Add the time of day and the name of the sender to each message."""
    return [dict(message, time=_clock_time(message["at"]), who=SENDERS.get(message["sender"], message["sender"]))
            for message in view["messages"]]


def _not_found(error):
    """Answer a page about a conversation that does not exist."""
    return flask.render_template("not_found.html"), 404


def _add_headers(response):
    """Put the security headers on every answer of these pages."""
    response.headers.update(HEADERS)
    return response


def _guard():
    """Refuse posts from other sites to the console, and ask for a login."""
    path = flask.request.path.rstrip("/")
    if path != "/console" and not path.startswith("/console/"):
        return None
    origin = flask.request.headers.get("Origin")
    if flask.request.method == "POST" and origin is not None and urllib.parse.urlsplit(origin).netloc != flask.request.host:
        return "Forbidden: this request came from another site.", 403
    if path != "/console/login" and not flask.session.get("logged_in"):
        return flask.redirect("/console/login", 302)
    return None


def _register_chat(pages, agent):
    """Add the routes of the customer's chat. The conversation id is the secret."""

    @pages.get("/chat/<conversation_id>")
    def chat(conversation_id):
        """Show the chat page with its message frame and the input."""
        view = agent.conversation(conversation_id)
        return flask.render_template("chat.html", view=view, closed=view["state"] in CLOSED_STATES)

    @pages.get("/chat/<conversation_id>/messages")
    def chat_messages(conversation_id):
        """Show the messages, and nothing of the desk's timeline."""
        view = agent.conversation(conversation_id)
        return flask.render_template("chat_messages.html", view=view, messages=_messages(view))

    @pages.post("/chat/<conversation_id>/send")
    def chat_send(conversation_id):
        """Give one message of the customer to the agent."""
        text = flask.request.form.get("text", "").replace("\x00", "")
        if text.strip() and len(text) <= MAX_CHAT_CHARACTERS:
            try:
                agent.receive(conversation_id, text)
            except ConversationNotFound:
                raise
            except Exception as error:  # any bug: only the type is logged, the message could hold customer data
                logger.error("message failed with %s", type(error).__name__)
                if hasattr(agent, "fail_safe"):
                    agent.fail_safe(conversation_id)
        return flask.redirect("/chat/" + urllib.parse.quote(conversation_id), 303)


def _register_login(pages, settings):
    """Add the front door: the start page, login and logout."""

    @pages.get("/")
    def home():
        """Send visitors to the console."""
        return flask.redirect("/console", 302)

    @pages.get("/console/login")
    def login_form():
        """Ask for the password."""
        return flask.render_template("login.html", wrong=False)

    @pages.post("/console/login")
    def login():
        """Mark the session as logged in when the password is right."""
        given = flask.request.form.get("password", "").encode("utf-8")
        if not hmac.compare_digest(given, settings["console_password"].encode("utf-8")):
            return flask.render_template("login.html", wrong=True), 401
        flask.session["logged_in"] = True
        return flask.redirect("/console", 303)

    @pages.post("/console/logout")
    def logout():
        """Forget the session."""
        flask.session.clear()
        return flask.redirect("/console/login", 303)


def _query():
    """Return the filter values of the address that are not empty."""
    names = ("state", "reason_code", "language", "brand", "scope", "q")
    return {name: flask.request.args[name] for name in names if flask.request.args.get(name)}


def _scope_tenant(settings, query):
    """Return the tenant whose conversations are shown, or None for all of them."""
    if query.get("scope") == "all" or not settings["demo_tms_api_key"]:
        return None
    return pii.tenant_id(settings["demo_tms_api_key"])


def _rows(agent, query, tenant):
    """Return the conversations that match the filters, ready to show."""
    filters = {name: query.get(name) for name in ("state", "reason_code", "language", "brand")}
    wanted = query.get("q", "").strip().casefold()
    now = agent.now()
    rows = []
    for row in agent.list_conversations(limit=ALL_ROWS, tenant=tenant, **filters):
        if wanted in (row["customer_name"] or "").casefold() or wanted in row["awb"].casefold():
            rows.append(dict(
                row, reason=REASONS.get(row["reason_code"], row["reason_code"]),
                language_name=LANGUAGES.get(row["language"], row["language"]), ago=_ago(row["updated_at"], now),
                state_name=STATES.get(row["state"], row["state"]), rescued=row["outcome"] in RESCUED_OUTCOMES))
    return rows


def _segments(by_outcome):
    """Cut the outcome bar into one piece per outcome, with its place and width in percent."""
    total = sum(by_outcome.values())
    segments, left = [], 0.0
    for outcome, label in OUTCOMES.items():
        count = by_outcome.get(outcome, 0)
        if count:
            width = 100 * count / total
            segments.append({"outcome": outcome, "label": label, "count": count,
                             "x": "%.3f%%" % left, "width": "%.3f%%" % width})
            left += width
    return segments


def _register_overview(pages, agent, settings):
    """Add the console and the list inside it."""

    @pages.get("/console")
    def console():
        """Show the filters, the test form and the frame with the list."""
        query = _query()
        rows = agent.list_conversations(limit=ALL_ROWS, tenant=_scope_tenant(settings, query))
        brands = {row["brand"] for row in rows} | ({query["brand"]} if "brand" in query else set())
        return flask.render_template(
            "console.html", query=query, list_url="/console/list?" + urllib.parse.urlencode(query),
            states=STATES, reasons=REASONS, languages=LANGUAGES, brands=sorted(brands), note=NOTES.get(flask.request.args.get("note")))

    @pages.get("/console/list")
    def console_list():
        """Show the numbers and the conversations. The frame reloads itself."""
        query = _query()
        tenant = _scope_tenant(settings, query)
        fee = settings.get("message_fee_inr", 0.0)
        numbers = compute_metrics(agent.database, usd_inr=agent.settings.get("usd_inr", 90.0),
                                  tenant=tenant, message_fee_inr=fee)
        rows = _rows(agent, query, tenant)
        return flask.render_template(
            "console_list.html", rows=rows[:MAX_ROWS], found=len(rows), numbers=numbers, fee=fee,
            filtered=bool(set(query) - {"scope"}), demo_only=tenant is not None,
            segments=_segments(numbers["by_outcome"]), refresh_url="/console/list?" + urllib.parse.urlencode(query))


def _register_conversation(pages, agent):
    """Add the page of one conversation and its frame."""

    @pages.get("/console/c/<conversation_id>")
    def conversation(conversation_id):
        """Show one conversation with the buttons that make sense in its state."""
        view = agent.conversation(conversation_id)
        name = agent.database.one("SELECT customer_name FROM conversations WHERE id = ?", (conversation_id,))
        can_retry = (hasattr(agent, "retry_write") and "key" in (view["pending"] or {})
                     and view["state"] in ("needs_human", "awaiting_confirmation"))
        return flask.render_template(
            "conversation.html", view=view, customer_name=name["customer_name"], can_retry=can_retry,
            reason=REASONS.get(view["reason_code"], view["reason_code"]),
            state_name=STATES.get(view["state"], view["state"]), outcome=OUTCOMES.get(view["outcome"], view["outcome"] or "No outcome yet"),
            note=NOTES.get(flask.request.args.get("note")))

    @pages.get("/console/c/<conversation_id>/thread")
    def thread(conversation_id):
        """Show the messages and the timeline."""
        view = agent.conversation(conversation_id)
        events = [dict(event, time=_clock_time(event["at"]), words=EVENTS.get(event["kind"], event["kind"]))
                  for event in view["events"]]
        return flask.render_template("thread.html", view=view, messages=_messages(view), events=events)


def _back(conversation_id, note=None):
    """Return to the page of a conversation after a button."""
    return flask.redirect("/console/c/" + urllib.parse.quote(conversation_id) + ("?note=" + note if note else ""), 303)


def _register_actions(pages, agent):
    """Add the buttons with which the desk steps into a conversation."""
    desk = threading.Lock()  # so that the state we checked is still the state when we act

    @pages.post("/console/c/<conversation_id>/takeover")
    def takeover(conversation_id):
        """Silence the agent, once: a second click adds nothing to the timeline."""
        with desk:
            if agent.conversation(conversation_id)["state"] != "human":
                agent.take_over(conversation_id)
        return _back(conversation_id)

    @pages.post("/console/c/<conversation_id>/handback")
    def handback(conversation_id):
        """Give the conversation back to the agent."""
        with desk:
            agent.hand_back(conversation_id)
        return _back(conversation_id)

    @pages.post("/console/c/<conversation_id>/retry")
    def retry(conversation_id):
        """Send a confirmed change to the TMS again."""
        if hasattr(agent, "retry_write"):
            agent.retry_write(conversation_id)
        return _back(conversation_id)

    @pages.post("/console/c/<conversation_id>/message")
    def message(conversation_id):
        """Store a message of the desk, only while a person has the conversation."""
        text = flask.request.form.get("text", "").replace("\x00", "")
        if text.strip():
            with desk:
                # An old page may still show the form after someone handed the conversation back.
                if agent.conversation(conversation_id)["state"] not in ("human", "opted_out"):
                    return _back(conversation_id, "not_with_desk")
                try:
                    agent.send_as_human(conversation_id, text)
                except ValueError:
                    return _back(conversation_id, "opted_out")
        return _back(conversation_id)


def _register_test_form(pages, agent, settings):
    """Add the form with which a visitor tries the whole flow."""

    @pages.post("/console/test-ndr")
    def test_ndr():
        """Make a sandbox NDR and open its conversation."""
        # Imported here, because app.web imports this module.
        from app.web import ApiError, make_test_ndr

        try:
            made = make_test_ndr(agent, settings, flask.request.form)
        except ApiError as error:
            return flask.redirect("/console?note=" + TEST_NDR_NOTES.get(error.code, "unreachable"), 303)
        except TmsError:
            return flask.redirect("/console?note=unreachable", 303)
        return _back(made["conversation_id"])


def register(app, agent, settings):
    """Add all pages to the app. A blueprint keeps their headers and error page away from the API."""
    pages = flask.Blueprint("pages", __name__)
    pages.before_request(_guard)
    pages.after_request(_add_headers)
    pages.register_error_handler(ConversationNotFound, _not_found)
    _register_chat(pages, agent)
    _register_login(pages, settings)
    _register_overview(pages, agent, settings)
    _register_conversation(pages, agent)
    _register_actions(pages, agent)
    _register_test_form(pages, agent, settings)
    app.register_blueprint(pages)
