"""The HTTP API around the agent: test hooks, customer chat, ops console and scheduler endpoints."""

import hmac
import logging

import flask

from app import pages
from app.agent import ConversationNotFound, NdrNotFound
from app.clock import Clock
from app.metrics import compute_metrics
from app.poller import poll_new_ndrs
from app.tms_client import TmsError

logger = logging.getLogger("web")

MAX_BODY_BYTES = 64 * 1024
MAX_CHAT_CHARACTERS = 1000
MAX_LIST_LIMIT = 1000


class ApiError(Exception):
    """A request we refuse. It carries the status and the code of the error answer."""

    def __init__(self, status, code, message):
        """Keep what the error answer needs."""
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _error(status, code, message):
    """Build an error answer in the one shape the API uses."""
    return flask.jsonify({"error": {"code": code, "message": message}}), status


def _json_body():
    """Return the body as a dict, or refuse the request."""
    body = flask.request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        raise ApiError(400, "BAD_REQUEST", "the body must be a JSON object")
    return body


def _text_field(body, name):
    """Return a text field that is not empty, or refuse the request."""
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ApiError(400, "BAD_REQUEST", name + " must be a text that is not empty")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        # A lone surrogate is allowed in JSON, but no database or URL can take it.
        raise ApiError(400, "BAD_REQUEST", name + " is not valid Unicode")
    return value


def _same_secret(given, expected):
    """Compare two secrets in a time that does not tell how much of them matched."""
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def _check_request(settings):
    """Guard every route group in one place, so a new route under a prefix is guarded too."""
    path = flask.request.path.rstrip("/")  # Routes also match with a slash at the end.
    if path.startswith("/api/eval/") and not settings["eval_hooks"]:
        raise ApiError(404, "NOT_FOUND", "not found")
    if path.startswith("/api/console/") and path != "/api/console/login":
        if not flask.session.get("logged_in"):
            raise ApiError(401, "UNAUTHORIZED", "log in first")
    if path.startswith("/internal/"):
        token = flask.request.headers.get("X-Internal-Token", "")
        if not _same_secret(token, settings["internal_token"]):
            raise ApiError(403, "FORBIDDEN", "wrong or missing token")
    # Only the API takes JSON. The pages post ordinary forms.
    if flask.request.method == "POST" and path.startswith(("/api/", "/internal/")) and flask.request.get_data():
        _json_body()  # Also routes that read nothing refuse a body that is not an object.


def _tms_failure(error):
    """Tell a wrong TMS key apart from a TMS that does not work, without repeating its message."""
    if error.status == 401:
        return _error(401, "TMS_UNAUTHORIZED", "the TMS refused the API key")
    return _error(502, "TMS_UNAVAILABLE", "the TMS could not be used, try again later")


def _other_failure(error):
    """Answer errors of Flask, such as an unknown route, and bugs, both in our JSON shape."""
    status = getattr(error, "code", None)
    name = getattr(error, "name", None)
    if isinstance(status, int) and isinstance(name, str):
        return _error(status, name.upper().replace(" ", "_"), name.lower())
    # Only the type is logged, as the message of a bug could hold customer data.
    logger.error("unexpected %s in %s", type(error).__name__, flask.request.endpoint)
    return _error(500, "INTERNAL", "something went wrong")


def _register_errors(app):
    """Make sure that every failure is answered as JSON."""
    app.register_error_handler(ApiError, lambda error: _error(error.status, error.code, error.message))
    app.register_error_handler(NdrNotFound, lambda error: _error(404, "NDR_NOT_FOUND", "no NDR has this AWB"))
    app.register_error_handler(
        ConversationNotFound, lambda error: _error(404, "CONVERSATION_NOT_FOUND", "no such conversation"))
    app.register_error_handler(TmsError, _tms_failure)
    app.register_error_handler(Exception, _other_failure)


def _deliver(agent, conversation_id, text):
    """Give one message to the agent. A bug hands the customer to the desk instead of failing them."""
    try:
        return agent.receive(conversation_id, text)
    except ConversationNotFound:
        raise
    except Exception as error:  # any bug: only its type is logged, the message could hold customer data
        logger.error("message failed with %s", type(error).__name__)
        return agent.fail_safe(conversation_id)


def _register_hooks(app, agent):
    """Add the two routes that the contest tests call."""

    @app.post("/api/eval/conversations")
    def eval_start():
        """Start the conversation of one shipment."""
        body = _json_body()
        awb = _text_field(body, "awb")
        api_key = _text_field(body, "tms_api_key")
        if not (api_key.isascii() and api_key.isprintable()) or " " in api_key:
            raise ApiError(400, "BAD_REQUEST", "tms_api_key has characters that a key cannot have")
        return flask.jsonify(agent.start(awb, api_key))

    @app.post("/api/eval/conversations/<conversation_id>/messages")
    def eval_message(conversation_id):
        """Deliver one customer message and answer when the agent has finished acting on it."""
        text = _text_field(_json_body(), "text")
        return flask.jsonify(_deliver(agent, conversation_id, text))


def _register_chat(app, agent):
    """Add the routes of the customer's chat page. The conversation id is the secret."""

    @app.get("/api/chat/<conversation_id>")
    def chat_view(conversation_id):
        """Show the customer the messages, and nothing of the desk's timeline."""
        view = agent.conversation(conversation_id)
        return flask.jsonify({"conversation_id": view["id"], "brand": view["brand"], "state": view["state"],
                              "messages": view["messages"]})

    @app.post("/api/chat/<conversation_id>/messages")
    def chat_message(conversation_id):
        """Take one message from the chat page and return the replies."""
        text = _text_field(_json_body(), "text")
        if len(text) > MAX_CHAT_CHARACTERS:
            raise ApiError(400, "BAD_REQUEST", "text is longer than %d characters" % MAX_CHAT_CHARACTERS)
        return flask.jsonify(_deliver(agent, conversation_id, text))


def _register_login(app, settings):
    """Add login and logout of the ops desk."""

    @app.post("/api/console/login")
    def login():
        """Mark the session as logged in when the password is right."""
        password = _text_field(_json_body(), "password")
        if not _same_secret(password, settings["console_password"]):
            raise ApiError(401, "UNAUTHORIZED", "wrong password")
        flask.session["logged_in"] = True
        return flask.jsonify({"ok": True})

    @app.post("/api/console/logout")
    def logout():
        """Forget the session."""
        flask.session.clear()
        return flask.jsonify({"ok": True})


def _list_limit():
    """Read the limit of the conversation list from the query string."""
    text = flask.request.args.get("limit", "200")
    if not text.isdecimal() or len(text) > 4 or not 1 <= int(text) <= MAX_LIST_LIMIT:
        raise ApiError(400, "BAD_REQUEST", "limit must be a number from 1 to %d" % MAX_LIST_LIMIT)
    return int(text)


def _register_desk_views(app, agent, settings):
    """Add the routes with which the desk reads."""

    @app.get("/api/console/conversations")
    def console_list():
        """List conversations, filtered by the query values that are given."""
        filters = {}
        for name in ("state", "reason_code", "language", "brand"):
            filters[name] = flask.request.args.get(name) or None
        rows = agent.list_conversations(limit=_list_limit(), **filters)
        return flask.jsonify({"conversations": rows})

    @app.get("/api/console/conversations/<conversation_id>")
    def console_view(conversation_id):
        """Show one conversation with its timeline and the link of its chat."""
        view = agent.conversation(conversation_id)
        view["chat_url"] = "/chat/" + conversation_id
        return flask.jsonify(view)

    @app.get("/api/console/metrics")
    def console_metrics():
        """Show the numbers of all conversations."""
        return flask.jsonify(compute_metrics(agent.database, usd_inr=agent.settings.get("usd_inr", 90.0),
                                             message_fee_inr=settings.get("message_fee_inr", 0.0)))


def _register_desk_actions(app, agent):
    """Add the routes with which the desk steps into a conversation."""

    @app.post("/api/console/conversations/<conversation_id>/takeover")
    def takeover(conversation_id):
        """Silence the agent. The answer shows the real state: an opted-out customer stays so."""
        agent.take_over(conversation_id)
        return flask.jsonify({"state": agent.conversation(conversation_id)["state"]})

    @app.post("/api/console/conversations/<conversation_id>/handback")
    def handback(conversation_id):
        """Give the conversation back. Only a taken-over one changes, and the answer shows the state."""
        agent.hand_back(conversation_id)
        return flask.jsonify({"state": agent.conversation(conversation_id)["state"]})

    @app.post("/api/console/conversations/<conversation_id>/retry")
    def retry(conversation_id):
        """Carry out a confirmed action again, with the same key."""
        return flask.jsonify(agent.retry_write(conversation_id))

    @app.post("/api/console/conversations/<conversation_id>/messages")
    def human_message(conversation_id):
        """Store a message written by the desk."""
        text = _text_field(_json_body(), "text")
        try:
            agent.send_as_human(conversation_id, text)
        except ValueError:
            raise ApiError(409, "OPTED_OUT", "this customer opted out of messages")
        return flask.jsonify({"ok": True})


def _demo_key(settings):
    """Return the key of the demo tenant, or refuse the request when there is none."""
    if not settings["demo_tms_api_key"]:
        raise ApiError(400, "NO_DEMO_KEY", "no demo TMS key is configured")
    return settings["demo_tms_api_key"]


def _create_sandbox_ndr(client, reason_code, language, customer_name):
    """Ask the TMS for a sandbox NDR and name its refusals in a way the console understands."""
    try:
        return client.create_test_ndr(reason_code, language, customer_name)
    except TmsError as error:
        if error.status == 401:
            # A 401 on a console route means "log in first", so a refused key needs its own answer.
            raise ApiError(502, "DEMO_KEY_REFUSED", "the TMS refused the demo key")
        if error.status == 422:
            raise ApiError(400, "BAD_REQUEST", "the TMS refused these values")
        raise


def make_test_ndr(agent, settings, body):
    """Create a sandbox NDR and start its conversation, for the API route and the console form."""
    api_key = _demo_key(settings)
    reason_code = _text_field(body, "reason_code")
    language = _text_field(body, "language")
    customer_name = _text_field(body, "customer_name")
    item = _create_sandbox_ndr(agent.tms_for_key(api_key), reason_code, language, customer_name)
    conversation_id = agent.start_with_ndr(item, api_key)["conversation_id"]
    return {"conversation_id": conversation_id, "awb": item["awb"], "chat_url": "/chat/" + conversation_id}


def _register_test_ndr(app, agent, settings):
    """Add the button that makes a sandbox NDR for a demo."""

    @app.post("/api/console/test-ndr")
    def test_ndr():
        """Answer the new conversation of a sandbox NDR."""
        _demo_key(settings)  # Without a key that is the answer, whatever the body holds.
        return flask.jsonify(make_test_ndr(agent, settings, _json_body())), 201


def _poll_demo_tenant(agent, settings, cursor):
    """Start conversations for new NDRs of the demo tenant and return the counts."""
    api_key = _demo_key(settings)
    return poll_new_ndrs(agent, agent.tms_for_key(api_key), api_key, cursor,
                         max_new=settings["poll_max_new"], max_pages=settings["poll_max_pages"],
                         brands=settings.get("pilot_brands", ()))


def _register_scheduler(app, run_tick, run_poll):
    """Add the two routes that a scheduler calls every minute."""

    @app.post("/internal/tick")
    def tick():
        """Send due reminders and hand silent conversations to the desk."""
        return flask.jsonify(run_tick())

    @app.post("/internal/poll")
    def poll():
        """Start conversations for new NDRs of the demo tenant."""
        return flask.jsonify(run_poll())


def _start_clock(settings, run_tick, run_poll):
    """Start the clock inside the service when the settings ask for it, else return None."""
    if not settings.get("internal_clock"):
        return None
    poll = run_poll if settings["demo_tms_api_key"] else None
    return Clock(run_tick, poll, seconds=settings.get("clock_seconds", 60)).start()


def create_app(agent, settings):
    """Build a fresh Flask app around one agent."""
    app = flask.Flask(__name__)
    app.secret_key = settings["secret_key"]
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"  # Another site cannot post with the desk's cookie.
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = bool(settings.get("cookie_secure", False))
    app.url_map.strict_slashes = False  # Set before the routes are added, so that it counts for all.
    app.before_request(lambda: _check_request(settings))
    _register_errors(app)
    cursor = {"page": 1}  # Kept for the life of the app, so each poll goes on where the last one stopped.

    def run_tick():
        """Send due reminders and hand silent conversations to the desk."""
        return agent.tick()

    def run_poll():
        """Start conversations for new NDRs of the demo tenant."""
        return _poll_demo_tenant(agent, settings, cursor)

    # Cloud Run keeps some paths that end in z for itself, so there are two.
    @app.get("/health")
    @app.get("/healthz")
    def health():
        """Tell Cloud Run that the service is up."""
        return flask.jsonify({"ok": True})

    _register_hooks(app, agent)
    _register_chat(app, agent)
    _register_login(app, settings)
    _register_desk_views(app, agent, settings)
    _register_desk_actions(app, agent)
    _register_test_ndr(app, agent, settings)
    _register_scheduler(app, run_tick, run_poll)
    pages.register(app, agent, settings)
    app.extensions["ndr_clock"] = _start_clock(settings, run_tick, run_poll)
    return app
