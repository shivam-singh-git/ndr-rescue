#!/usr/bin/env python3
"""Pass/fail checks for piece P5 (the chat page and the ops console, rendered on the server).

Everything goes through Flask's test client, with the agent wired to the fake TMS.
The last line printed is CHECK: PASS or CHECK: FAIL.
"""
import ast
import datetime
import glob
import html.parser
import importlib
import os
import re
import subprocess
import sys

if os.environ.get("NDR_P5_CHECK_RUNNING"):
    # The check of piece P6 calls this file and this file calls that one. The inner run stops here.
    print("CHECK: PASS (nested run, skipped)")
    sys.exit(0)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)
PASSWORD = "desk-pass-1"
TEMPLATES = ("base.html", "login.html", "console.html", "console_list.html", "conversation.html", "thread.html", "chat.html",
             "chat_messages.html", "not_found.html")
HEADERS = {"Content-Security-Policy": "default-src 'self'", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
NAMES = ("Asha One", "Bala Two", "Chitra Three", "Dev Four", "Esha Five", "Farid Six")
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
NASTY = "<script>alert(1)</script><b>bold</b> hello"
SEEN = []  # every HTML answer the checks fetched, for the rules that hold on all pages


def check(name, condition, detail=""):
    """Record and print one pass or fail line."""
    if condition:
        print("ok   " + name)
    else:
        FAILURES.append(name)
        print("FAIL " + name + ((" :: " + repr(detail)) if detail != "" else ""))


def guarded(name, function, *arguments):
    """Run one group of checks. An exception counts as one failure."""
    try:
        function(*arguments)
    except Exception as error:  # a crash in a check group must not stop the run
        FAILURES.append(name)
        print("FAIL " + name + " :: raised " + repr(error))


class Clock:
    """A clock that the checks move by hand."""

    def __init__(self, moment):
        self.moment = moment

    def now(self):
        return self.moment

    def advance(self, seconds):
        self.moment = self.moment + datetime.timedelta(seconds=seconds)


def ndr_event(index, attempted_at="2026-12-21T03:00:00.000Z"):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": attempted_at,
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": NAMES[index % len(NAMES)], "phone": "98%08d" % index, "preferred_language": "en"},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


class World:
    """A fake TMS, an agent wired to it, and the Flask app around the agent."""

    def __init__(self, events, **overrides):
        self.tms = importlib.import_module("app.tms_client")
        self.fake = importlib.import_module("tests.fake_tms").FakeTms(ndr_events=events, today=lambda: MONDAY)
        self.base = self.fake.start()
        self.limiter = self.tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
        self.clock = Clock(START)
        self.database = importlib.import_module("app.db").Database("sqlite:///:memory:")
        self.agent = importlib.import_module("app.agent").Agent(self.database, self.tms_for_key, now=self.clock.now)
        settings = {"eval_hooks": True, "console_password": PASSWORD, "secret_key": "check-secret-key", "internal_token": "sched-token-1",
                    "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 1, "usd_inr": 90.0, "message_fee_inr": 0.0}
        settings.update(overrides)
        self.app = importlib.import_module("app.web").create_app(self.agent, settings)

    def tms_for_key(self, api_key):
        return self.tms.TmsClient(api_key, base_url=self.base, limiter=self.limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    def start(self, index):
        return self.agent.start("DLVE%06d" % index, "test-key")["conversation_id"]

    def stop(self):
        self.fake.stop()


class ElementReader(html.parser.HTMLParser):
    """Finds the element with one id in a page and keeps its text and its attributes."""

    def __init__(self, element_id):
        super().__init__(convert_charrefs=True)
        self.element_id = element_id
        self.depth = 0
        self.inside_at = None
        self.found = False
        self.attributes = {}
        self.pieces = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if not self.found and attributes.get("id") == self.element_id:
            self.found = True
            self.attributes = attributes
            if tag not in VOID_TAGS:
                self.inside_at = self.depth
        if tag not in VOID_TAGS:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or self.depth == 0:
            return
        self.depth -= 1
        if self.inside_at is not None and self.depth == self.inside_at:
            self.inside_at = None

    def handle_data(self, data):
        if self.inside_at is not None:
            self.pieces.append(data)

    @property
    def text(self):
        return " ".join(" ".join(self.pieces).split())


def element(page, element_id):
    reader = ElementReader(element_id)
    reader.feed(page)
    return reader


def fetch(client, path, **arguments):
    """GET a page, remember it for the rules that hold on all pages, and return (response, text)."""
    response = client.get(path, **arguments)
    page = response.get_data(as_text=True)
    if "text/html" in (response.content_type or ""):
        SEEN.append((path, response, page))
    return response, page


def goes_to(response, ending, status=303):
    return response.status_code == status and response.headers.get("Location", "").split("?")[0].endswith(ending)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def is_blue(red, green, blue):
    """True for blue and cyan tones. Violet (more red than green) is allowed."""
    return blue > red + 60 and green >= red and blue >= green


def check_files():
    missing = [name for name in TEMPLATES if not os.path.isfile("app/templates/" + name)]
    check("files: the nine templates exist", not missing, missing)
    for path in ("app/pages.py", "app/static/app.css", "tests/test_pages.py"):
        check("file exists: " + path, os.path.isfile(path))
    check("files: no JavaScript file is shipped", not glob.glob("app/static/**/*.js", recursive=True))
    check("app/pages.py has at most 330 lines", len(read("app/pages.py").splitlines()) <= 330, len(read("app/pages.py").splitlines()))
    check("app/static/app.css has at most 430 lines", len(read("app/static/app.css").splitlines()) <= 430)
    for path in sorted(glob.glob("app/templates/*.html")):
        source = read(path)
        check(path + " has at most 120 lines", len(source.splitlines()) <= 120, len(source.splitlines()))
        check(path + ": no script, no inline style, no event handler, no |safe",
              not re.search(r"<script|<style|\sstyle\s*=|\son[a-z]+\s*=\s*[\"']|\|\s*safe\b|https?://(?!www\.w3\.org/)", source, re.I))
    tree = ast.parse(read("app/pages.py"))
    too_long = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
    check("app/pages.py keeps every function to 40 lines", not too_long, too_long)
    bare = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
    check("app/pages.py gives every class and function a docstring", not bare, bare)
    check("app/pages.py never marks text as safe HTML", "Markup" not in read("app/pages.py"))
    tests = ast.parse(read("tests/test_pages.py"))
    count = len([node for node in ast.walk(tests) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")])
    check("tests/test_pages.py has at least 15 test methods", count >= 15, count)


def check_style():
    path = "app/static/app.css"
    low = read(path).lower()
    check(path + ": the design values are custom properties", len(re.findall(r"^\s*--[a-z0-9-]+\s*:", low, re.M)) >= 12 and ":root" in low)
    check(path + ": the page background #0b0911 and the four accents", all(colour in low for colour in ("#0b0911", "#ff6b5e", "#f5a524", "#a3e635", "#a78bfa")))
    check(path + ": motion only when the visitor accepts motion", "prefers-reduced-motion" in low)
    check(path + ": visible keyboard focus", ":focus-visible" in low)
    check(path + ": a layout for small and for large screens", re.search(r"@media[^{]*(max|min)-width", low) is not None)
    check(path + ": the system font stack and the monospace stack", "system-ui" in low and "ui-monospace" in low)
    check(path + ": nothing loaded from elsewhere", "@import" not in low and "url(" not in low)
    check(path + ": no pure black background", not re.search(r"background(-color)?\s*:\s*(#000\b|#000000|black)", low))
    blues = [value for value in re.findall(r"#([0-9a-f]{6})\b", low) if is_blue(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))]
    check(path + ": no blue or cyan colour", not blues and not re.search(r":\s*(blue|cyan|navy|dodgerblue|royalblue|skyblue)\b", low), blues)
    check(path + ": the frames have a rule", "iframe" in low)


def check_login(world, client):
    check("GET / goes to the console", goes_to(client.get("/"), "/console", 302))
    for path in ("/console", "/console/list", "/console/c/" + world.first):
        check("without a login %s goes to the login page" % path.split("/c/")[0], goes_to(client.get(path), "/console/login", 302))
    response = client.post("/console/c/%s/takeover" % world.second)
    check("without a login a button does nothing", response.status_code in (302, 303) and world.agent.conversation(world.second)["state"] == "open")
    response, page = fetch(client, "/console/login")
    check("the login page has the form", response.status_code == 200 and element(page, "login-form").found and 'type="password"' in page)
    response = client.post("/console/login", data={"password": "wrong"})
    page = response.get_data(as_text=True)
    SEEN.append(("/console/login (wrong password)", response, page))
    check("a wrong password shows the form again with status 401", response.status_code == 401 and element(page, "login-form").found)
    check("the right password goes to the console", goes_to(client.post("/console/login", data={"password": PASSWORD}), "/console"))
    check("the same login opens the API", client.get("/api/console/metrics").status_code == 200)


def check_console(world, client):
    response, page = fetch(client, "/console")
    wanted = ('name="state"', 'name="reason_code"', 'name="language"', 'name="brand"', 'name="scope"', 'name="q"')
    check("console: the filter form with its six fields", response.status_code == 200 and element(page, "filters").found and all(name in page for name in wanted),
          [name for name in wanted if name not in page])
    frame = element(page, "list-frame")
    check("console: the list frame and the test form", frame.attributes.get("src", "").startswith("/console/list") and bool(frame.attributes.get("title"))
          and element(page, "test-ndr-form").found, frame.attributes)
    response, page = fetch(client, "/console?state=resolved&q=asha")
    check("console: the frame keeps the filters", "state=resolved" in element(page, "list-frame").attributes.get("src", "")
          and "q=asha" in element(page, "list-frame").attributes.get("src", ""), element(page, "list-frame").attributes)

    response, page = fetch(client, "/console/list")
    rows = element(page, "conversation-list").text
    numbers = element(page, "metrics-line").text
    check("list: the customers and the reason in plain words", all(name in rows for name in NAMES[:3]) and "Could not reach customer" in rows, rows[:300])
    check("list: the sentence holds 3 contacted, 1 rescued, 33.3%", "3" in numbers and "33.3" in numbers, numbers)
    check("list: with a fee of 0 the sentence says that message fees are not set", "not set" in numbers.lower(), numbers)
    check("list: reloads itself and has the outcome bar", 'http-equiv="refresh"' in page.lower() and element(page, "outcome-bar").found and "<rect" in page)
    check("list: each row opens its conversation in the whole window", 'href="/console/c/%s"' % world.first in page and 'target="_top"' in page)
    check("list: the demo scope hides other tenants", "Zed Other" not in rows, rows[:200])
    response, page = fetch(client, "/console/list?scope=all")
    check("list: scope=all shows them", "Zed Other" in element(page, "conversation-list").text)
    response, page = fetch(client, "/console/list?state=resolved")
    rows = element(page, "conversation-list").text
    check("list: the state filter", NAMES[0] in rows and NAMES[1] not in rows, rows[:200])
    check("list: the frame reloads with its filter", "state=resolved" in page.split("</head>")[0], page[:400])
    response, page = fetch(client, "/console/list?q=bala")
    rows = element(page, "conversation-list").text
    check("list: q finds a name, ignoring case", NAMES[1] in rows and NAMES[0] not in rows, rows[:200])
    response, page = fetch(client, "/console/list?q=DLVE000000")
    rows = element(page, "conversation-list").text
    check("list: q finds an AWB", NAMES[0] in rows and NAMES[1] not in rows, rows[:200])
    response, page = fetch(client, "/console/list?q=zzzz")
    rows = element(page, "conversation-list").text
    check("list: an empty result says so in a sentence", "/console/c/" not in page and len(rows) >= 10, rows)


def check_conversation(world, client):
    agent, first, second, third = world.agent, world.first, world.second, world.third
    response, page = fetch(client, "/console/c/" + first)
    link = element(page, "chat-link").attributes
    check("conversation: AWB, chat link and thread frame",
          response.status_code == 200 and "DLVE000000" in page and link.get("href") == "/chat/" + first and "noopener" in link.get("rel", "")
          and element(page, "thread-frame").attributes.get("src", "").startswith("/console/c/%s/thread" % first), link)
    check("conversation: take over is offered, hand back and the desk form are not",
          element(page, "takeover-button").found and not element(page, "handback-button").found and not element(page, "desk-message-form").found)
    response, page = fetch(client, "/console/c/%s/thread" % second)
    check("thread: the messages, the timeline, the newest mark and the reload",
          "bold" in page and len(element(page, "timeline").text) >= 20 and 'id="newest"' in page and 'http-equiv="refresh"' in page.lower())
    check("thread: HTML in a customer message is shown as text", "<script>alert(1)" not in page and "<b>bold" not in page and "&lt;script&gt;" in page)

    check("take over: goes back to the conversation", goes_to(client.post("/console/c/%s/takeover" % second), "/console/c/" + second)
          and agent.conversation(second)["state"] == "human", agent.conversation(second)["state"])
    response, page = fetch(client, "/console/c/" + second)
    check("conversation: after a take over, hand back and the desk form are offered",
          element(page, "handback-button").found and element(page, "desk-message-form").found and not element(page, "takeover-button").found)
    check("desk message: stored as a human message", goes_to(client.post("/console/c/%s/message" % second, data={"text": "Hello from the desk"}), "/console/c/" + second)
          and "human" in [message["sender"] for message in agent.conversation(second)["messages"]])
    check("hand back: the agent has the conversation again", goes_to(client.post("/console/c/%s/handback" % second), "/console/c/" + second)
          and agent.conversation(second)["state"] == "open", agent.conversation(second)["state"])
    response = client.post("/console/c/%s/message" % third, data={"text": "Hello"})
    check("desk message to a customer who opted out: refused with a note", response.status_code == 303 and "note=opted_out" in response.headers.get("Location", ""),
          response.headers.get("Location"))
    response = client.post("/console/c/%s/takeover" % second, headers={"Origin": "https://evil.example"})
    check("a POST from another site is refused", response.status_code == 403 and agent.conversation(second)["state"] == "open", response.status_code)
    response, page = fetch(client, "/console/c/c0000000000000000")
    check("conversation: an unknown id is the 404 page", response.status_code == 404 and "text/html" in response.content_type)


def check_chat(world, client):
    agent, second, third = world.agent, world.second, world.third
    response, page = fetch(client, "/chat/" + second)
    box = element(page, "message-input").attributes
    check("chat: the form, the input and the frame",
          response.status_code == 200 and element(page, "message-form").found and box.get("name") == "text" and box.get("maxlength") == "1000"
          and element(page, "messages-frame").attributes.get("src", "").startswith("/chat/%s/messages" % second), box)
    response, page = fetch(client, "/chat/%s/messages" % second)
    check("chat messages: the opener, the newest mark and the reload",
          world.opener[:30] in " ".join(page.split()) and 'id="newest"' in page and 'http-equiv="refresh"' in page.lower(), page[:300])
    check("chat messages: HTML in a message is shown as text", "<script>alert(1)" not in page and "&lt;script&gt;" in page)
    check("chat messages: a desk message is labelled", "Support team" in page)
    before = len(agent.conversation(second)["messages"])
    check("chat: sending goes back to the chat", goes_to(client.post("/chat/%s/send" % second, data={"text": "Please come tomorrow morning"}), "/chat/" + second))
    view = agent.conversation(second)
    check("chat: the message is stored and the agent answered", len(view["messages"]) == before + 2 and view["state"] == "awaiting_confirmation", (len(view["messages"]), before, view["state"]))
    response = client.post("/chat/%s/send" % second, data={"text": "   "})
    check("chat: an empty message stores nothing", response.status_code == 303 and len(agent.conversation(second)["messages"]) == before + 2)
    response, page = fetch(client, "/chat/" + third)
    check("chat: an opted-out chat has no form", response.status_code == 200 and not element(page, "message-form").found)
    response, page = fetch(client, "/chat/c0000000000000000")
    check("chat: an unknown id is the 404 page", response.status_code == 404 and "text/html" in response.content_type)
    check("chat: sending to an unknown id is 404", client.post("/chat/c0000000000000000/send", data={"text": "hi"}).status_code == 404)


def check_test_ndr_and_logout(world, client):
    response = client.post("/console/test-ndr", data={"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Test Person"})
    location = response.headers.get("Location", "")
    check("test NDR: makes a conversation and opens it", response.status_code == 303 and "/console/c/" in location, (response.status_code, location))
    if "/console/c/" in location:
        made = location.split("/console/c/")[1].split("?")[0]
        check("test NDR: the conversation has its opener", len(world.agent.conversation(made)["messages"]) == 1)
    check("log out: goes to the login page", goes_to(client.post("/console/logout"), "/console/login"))
    check("log out: the console is closed again", goes_to(client.get("/console"), "/console/login", 302))


def check_all_pages():
    bad = [path for path, response, page in SEEN if not all(wanted in response.headers.get(name, "") for name, wanted in HEADERS.items())]
    check("every page carries the four headers", not bad, bad)
    bad = [path for path, response, page in SEEN if "frame-ancestors 'self'" not in response.headers.get("Content-Security-Policy", "")]
    check("every page forbids being framed by another site", not bad, bad)
    bad = [path for path, response, page in SEEN if re.search(r"<script|<style|\sstyle\s*=|\son[a-z]+\s*=\s*[\"']", page, re.I)]
    check("no page holds a script, a style block, an inline style or an event handler", not bad, bad)
    bad = [path for path, response, page in SEEN if re.search(r"https?://(?!www\.w3\.org/)", page)]
    check("no page points outside this site", not bad, bad)
    check("the checks saw at least 15 pages", len(SEEN) >= 15, len(SEEN))


def check_pages():
    world = World([ndr_event(index) for index in range(5)])
    try:
        agent = world.agent
        started = agent.start("DLVE000000", "test-key")
        world.first, world.opener = started["conversation_id"], " ".join(started["messages"][0]["text"].split())
        agent.receive(world.first, "Please come tomorrow evening")
        agent.receive(world.first, "Yes, correct")
        world.second = world.start(1)
        world.opener = " ".join(agent.conversation(world.second)["messages"][0]["text"].split())
        agent.receive(world.second, NASTY)
        world.third = world.start(2)
        agent.receive(world.third, "STOP")
        other = dict(ndr_event(4), ndr_id="NDRX00009", awb="DLVX000009")
        other["customer"] = dict(other["customer"], name="Zed Other", phone="9700000009")
        agent.start_with_ndr(other, "another-tenant-key")
        client = world.app.test_client()
        guarded("login", check_login, world, client)
        guarded("console", check_console, world, client)
        guarded("conversation", check_conversation, world, client)
        guarded("chat", check_chat, world, client)
        guarded("test NDR and log out", check_test_ndr_and_logout, world, client)
        guarded("all pages", check_all_pages)
    finally:
        world.stop()
    world = World([ndr_event(0)], demo_tms_api_key="wrong-key")
    try:
        client = world.app.test_client()
        client.post("/console/login", data={"password": PASSWORD})
        response = client.post("/console/test-ndr", data={"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Test"})
        check("test NDR: a refused demo key goes back to the console with a note",
              response.status_code == 303 and "/console/c/" not in response.headers.get("Location", "") and "note=" in response.headers.get("Location", ""),
              response.headers.get("Location"))
    finally:
        world.stop()


def check_numbers():
    events = [ndr_event(0), ndr_event(1), ndr_event(2, "2026-12-21T03:40:00.000Z"), ndr_event(3, "2026-12-21T03:45:00.000Z")]
    world = World(events, message_fee_inr=0.5)
    try:
        agent, metrics, pii = world.agent, importlib.import_module("app.metrics"), importlib.import_module("app.pii")
        first = world.start(0)
        agent.receive(first, "Please come tomorrow evening")
        agent.receive(first, "Yes, correct")
        world.start(1)
        world.clock.advance(20 * 60)
        world.start(2)  # attempted 10 minutes before this start
        world.clock.advance(40 * 60)
        world.start(3)  # attempted 45 minutes before this start
        other = dict(ndr_event(1), ndr_id="NDRX00001", awb="DLVX000001")
        agent.start_with_ndr(other, "another-tenant-key")
        tenant = pii.tenant_id("test-key")
        got = metrics.compute_metrics(world.database, usd_inr=90.0, tenant=tenant, message_fee_inr=0.5)
        sent = world.database.query("SELECT COUNT(*) AS n FROM messages m JOIN conversations c ON c.id = m.conversation_id "
                                    "WHERE m.sender IN ('agent', 'human') AND c.tenant = ?", (tenant,))[0]["n"]
        check("numbers: a tenant counts only its own conversations", got.get("conversations") == 4
              and metrics.compute_metrics(world.database).get("conversations") == 5, got.get("conversations"))
        check("numbers: messages_sent counts agent and desk messages", got.get("messages_sent") == sent and sent >= 6, (got.get("messages_sent"), sent))
        check("numbers: 2 new NDRs, 1 contacted within 30 minutes, 50.0%",
              (got.get("new_ndrs"), got.get("contacted_in_30_min"), got.get("contacted_in_30_min_percent")) == (2, 1, 50.0),
              (got.get("new_ndrs"), got.get("contacted_in_30_min"), got.get("contacted_in_30_min_percent")))
        check("numbers: the channel cost and the cost per rescued delivery",
              abs(got.get("channel_cost_inr", -1) - round(sent * 0.5, 2)) < 1e-9 and abs((got.get("cost_inr_per_rescued") or 0) - round(sent * 0.5, 4)) < 1e-9,
              (got.get("channel_cost_inr"), got.get("cost_inr_per_rescued"), sent))
        client = world.app.test_client()
        client.post("/console/login", data={"password": PASSWORD})
        numbers = element(client.get("/console/list").get_data(as_text=True), "metrics-line").text
        check("numbers: the sentence about the first 30 minutes", "30 min" in numbers and "50.0" in numbers, numbers)
        check("numbers: with a fee the sentence does not say that fees are not set", "not set" not in numbers.lower(), numbers)
    finally:
        world.stop()


def earlier_piece(path, env=None):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=2400, env=env)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    earlier_piece("ai/p4/check.py")
    if os.path.isfile("ai/p6/check.py") and "def log_id" in read("app/pii.py"):
        # That check calls this file again; the variable makes the inner run stop at once.
        earlier_piece("ai/p6/check.py", env=dict(os.environ, NDR_P5_CHECK_RUNNING="1"))
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=600)
    check("unit tests: the run passes", run.returncode == 0, (run.stdout + run.stderr)[-700:])


def main():
    guarded("files", check_files)
    if not os.path.isfile("app/pages.py") or not os.path.isfile("app/static/app.css"):
        print("CHECK: FAIL")
        return 1
    guarded("style", check_style)
    guarded("pages", check_pages)
    guarded("numbers", check_numbers)
    guarded("earlier pieces and unit tests", check_earlier_pieces_and_tests)
    print("")
    if FAILURES:
        print("%d failed: %s" % (len(FAILURES), "; ".join(FAILURES)))
        print("CHECK: FAIL")
        return 1
    print("CHECK: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
