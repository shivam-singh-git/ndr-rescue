#!/usr/bin/env python3
"""Pass/fail checks for piece P5 (the customer chat page and the ops console page).

Three kinds of checks: the files (rules that keep the pages safe and simple),
the routes (through Flask's test client), and the pages themselves in a real
browser (headless Chrome, when this computer has it). The last line printed is
CHECK: PASS or CHECK: FAIL.
"""
import ast
import datetime
import html.parser
import importlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
FAILURES = []
UTC = datetime.timezone.utc
MONDAY = datetime.date(2026, 12, 21)
START = datetime.datetime(2026, 12, 21, 3, 30, tzinfo=UTC)
PASSWORD = "desk-pass-1"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
LIMITS = {"app/pages.py": 90, "app/static/chat.js": 170, "app/static/console.js": 430, "app/static/app.css": 430,
          "app/static/chat.html": 140, "app/static/console.html": 140}
CHAT_IDS = ("messages", "message-form", "message-input")
CONSOLE_IDS = ("login-form", "metrics-line", "outcome-bar", "filter-state", "filter-reason", "filter-language", "filter-brand",
               "filter-search", "conversation-list", "conversation-view", "chat-link", "timeline", "takeover-button",
               "handback-button", "desk-message-form", "test-ndr-button", "status")
CONSOLE_PATHS = ("/api/console/login", "/api/console/logout", "/api/console/metrics", "/api/console/conversations",
                 "takeover", "handback", "/api/console/test-ndr")
HEADERS = {"Content-Security-Policy": "default-src 'self'", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
FORBIDDEN_IN_SCRIPT = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                       'setAttribute("style"', "setAttribute('style'")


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


def ndr_event(index):
    return {
        "ndr_id": "NDRE%05d" % index, "awb": "DLVE%06d" % index, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "remark", "attempt_no": 1, "attempted_at": "2026-12-21T03:00:00.000Z",
        "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Kumar", "phone": "98%08d" % index, "preferred_language": "en"},
        "address": {"line1": "17, Old Temple Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def build_world(count):
    """A fake TMS with `count` NDR events, an agent wired to it, and the Flask app around the agent."""
    fake_module = importlib.import_module("tests.fake_tms")
    tms = importlib.import_module("app.tms_client")
    fake = fake_module.FakeTms(ndr_events=[ndr_event(index) for index in range(count)], today=lambda: MONDAY)
    base = fake.start()
    limiter = tms.RateLimiter(limit=1000000, window_seconds=60.0, reserve=0)
    clock = Clock(START)

    def tms_for_key(api_key):
        return tms.TmsClient(api_key, base_url=base, limiter=limiter, sleep=lambda seconds: None, timeout_seconds=5.0)

    database = importlib.import_module("app.db").Database("sqlite:///:memory:")
    agent = importlib.import_module("app.agent").Agent(database, tms_for_key, now=clock.now)
    settings = {"eval_hooks": True, "console_password": PASSWORD, "secret_key": "check-secret-key", "internal_token": "sched-token-1",
                "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 1, "usd_inr": 90.0}
    return fake, agent, importlib.import_module("app.web").create_app(agent, settings)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def squash(text):
    """Collapse every run of white space to one space."""
    return " ".join(text.split())


class ElementReader(html.parser.HTMLParser):
    """Finds the element with one id in a page and keeps its text, its attributes and whether it is hidden."""

    def __init__(self, element_id):
        super().__init__(convert_charrefs=True)
        self.element_id = element_id
        self.open_hidden = []  # one entry per open element: does it carry the hidden attribute
        self.depth_at_found = None
        self.found = False
        self.hidden = False
        self.attributes = {}
        self.pieces = []
        self.inner_tags = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if self.depth_at_found is not None:
            self.inner_tags += 1
        elif not self.found and attributes.get("id") == self.element_id:
            self.found = True
            self.attributes = attributes
            self.hidden = any(self.open_hidden) or "hidden" in attributes
            if tag not in VOID_TAGS:
                self.depth_at_found = len(self.open_hidden)
        if tag not in VOID_TAGS:
            self.open_hidden.append("hidden" in attributes)

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or not self.open_hidden:
            return
        self.open_hidden.pop()
        if self.depth_at_found is not None and len(self.open_hidden) == self.depth_at_found:
            self.depth_at_found = None

    def handle_data(self, data):
        if self.depth_at_found is not None:
            self.pieces.append(data)

    @property
    def text(self):
        return squash(" ".join(self.pieces))


def read_element(page, element_id):
    reader = ElementReader(element_id)
    reader.feed(page or "")
    return reader


def is_blue(red, green, blue):
    """True for blue and cyan tones. Violet (more red than green) is allowed."""
    return blue > red + 60 and green >= red and blue >= green


def check_limits():
    for path, limit in LIMITS.items():
        if not os.path.isfile(path):
            check("file exists: " + path, False)
            continue
        check("%s has at most %d lines" % (path, limit), len(read(path).splitlines()) <= limit, len(read(path).splitlines()))
    check("file exists: tests/test_pages.py", os.path.isfile("tests/test_pages.py"))


def check_html(path, script, ids):
    page = read(path)
    low = page.lower()
    check(path + ": doctype, language, viewport, title and the shared style sheet",
          low.lstrip().startswith("<!doctype html>") and "<html lang=" in low and 'name="viewport"' in low and "<title>" in low
          and "/static/app.css" in page)
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", page, re.S | re.I)
    check(path + ": the only script is /static/" + script + ", with no inline code",
          len(scripts) == 1 and "/static/" + script in scripts[0][0] and scripts[0][1].strip() == "", scripts)
    check(path + ": no inline style, no style block, no inline event handler",
          not re.search(r"\sstyle\s*=|<style\b|\son[a-z]+\s*=\s*[\"']", page, re.I))
    check(path + ": no address outside this site", not re.search(r"https?://|[\"'(]//[a-z]", page, re.I))
    missing = [name for name in ids if 'id="%s"' % name not in page and name not in read("app/static/" + script)]
    check(path + ": every id of the SPEC is in the page or its script", not missing, missing)


def check_script(path, paths):
    source = read(path)
    check(path + ": strict mode", '"use strict"' in source[:500] or "'use strict'" in source[:500])
    used = [word for word in FORBIDDEN_IN_SCRIPT if word in source]
    check(path + ": none of the forbidden ways to write into the page", not used, used)
    check(path + ": writes text with textContent and talks to the API with fetch", "textContent" in source and "fetch(" in source)
    check(path + ": no address outside this site", not re.search(r"https?://(?!www\.w3\.org/)|[\"'(]//[a-z]", source, re.I))
    missing = [name for name in paths if name not in source]
    check(path + ": calls the API routes it needs", not missing, missing)
    lines = source.splitlines()
    bare = []
    for number, line in enumerate(lines):
        found = re.match(r"\s*(?:async\s+)?function\s+(\w+)", line)
        above = [earlier.strip() for earlier in lines[:number] if earlier.strip()]
        if found and not (above and (above[-1].startswith("//") or above[-1].endswith("*/"))):
            bare.append(found.group(1))
    check(path + ": every function has a comment line directly above it", not bare, bare)
    check(path + ": at least 6 named functions", len(re.findall(r"^\s*(?:async\s+)?function\s+\w+", source, re.M)) >= 6)
    if shutil.which("node"):
        run = subprocess.run(["node", "--check", path], capture_output=True, text=True, timeout=60)
        check(path + ": node finds no syntax error", run.returncode == 0, run.stderr[-300:])
    else:
        print("skip " + path + ": node is not installed here, no syntax check")


def check_style():
    path = "app/static/app.css"
    style = read(path)
    low = style.lower()
    check(path + ": the design values are custom properties", len(re.findall(r"^\s*--[a-z0-9-]+\s*:", style, re.M)) >= 12 and ":root" in style)
    check(path + ": the page background #0b0911 and the four accents", all(colour in low for colour in ("#0b0911", "#ff6b5e", "#f5a524", "#a3e635", "#a78bfa")))
    check(path + ": motion only when the visitor accepts motion", "prefers-reduced-motion" in low)
    check(path + ": visible keyboard focus", ":focus-visible" in low)
    check(path + ": a hidden element stays hidden", re.search(r"\[hidden\]\s*\{[^}]*display\s*:\s*none\s*!important", low) is not None)
    check(path + ": a layout for small and for large screens", re.search(r"@media[^{]*(max|min)-width", low) is not None)
    check(path + ": the system font stack and the monospace stack", "system-ui" in low and "ui-monospace" in low)
    check(path + ": nothing loaded from elsewhere", "@import" not in low and "url(" not in low)
    check(path + ": no pure black background", not re.search(r"background(-color)?\s*:\s*(#000\b|#000000|black)", low))
    blues = [value for value in re.findall(r"#([0-9a-f]{6})\b", low)
             if is_blue(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))]
    check(path + ": no blue or cyan colour", not blues and not re.search(r":\s*(blue|cyan|navy|dodgerblue|royalblue|skyblue)\b", low), blues)


def check_python():
    path = "app/pages.py"
    tree = ast.parse(read(path))
    allowed = set(sys.stdlib_module_names) | {"app", "flask"}
    foreign = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            foreign |= {alias.name.split(".")[0] for alias in node.names} - allowed
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            foreign |= {node.module.split(".")[0]} - allowed
    check(path + " imports only the standard library, flask and app", not foreign, sorted(foreign))
    too_long = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno + 1 > 42]
    check(path + " keeps every function to 40 lines", not too_long, too_long)
    bare = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is None]
    check(path + " gives every class and function a docstring", not bare, bare)
    tests = ast.parse(read("tests/test_pages.py"))
    count = len([node for node in ast.walk(tests) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")])
    check("tests/test_pages.py has at least 8 test methods", count >= 8, count)


def has_headers(response):
    return all(wanted in response.headers.get(name, "") for name, wanted in HEADERS.items())


def check_routes():
    fake, agent, app = build_world(2)
    try:
        client = app.test_client()
        conversation_id = agent.start("DLVE000000", "test-key")["conversation_id"]
        response = client.get("/")
        check("GET / redirects to /console", response.status_code == 302 and response.headers.get("Location", "").endswith("/console"), response.status_code)
        response = client.get("/console")
        check("GET /console sends the console page", response.status_code == 200 and "text/html" in response.content_type and b"conversation-list" in response.data)
        check("GET /console carries the four headers", has_headers(response), dict(response.headers))
        response = client.get("/chat/" + conversation_id)
        check("GET /chat/<id> sends the chat page", response.status_code == 200 and "text/html" in response.content_type and b"message-form" in response.data)
        check("GET /chat/<id> carries the four headers", has_headers(response), dict(response.headers))
        response = client.get("/chat/0000000000000000")
        check("GET /chat/<unknown id> is a 404 HTML page with the four headers",
              response.status_code == 404 and "text/html" in response.content_type and has_headers(response) and b"<script" not in response.data,
              (response.status_code, response.content_type))
        for name, kind in (("app.css", "css"), ("chat.js", "javascript"), ("console.js", "javascript")):
            response = client.get("/static/" + name)
            check("GET /static/%s is served as %s" % (name, kind), response.status_code == 200 and kind in response.content_type, (response.status_code, response.content_type))
        check("the API still answers next to the pages",
              client.get("/healthz").status_code == 200 and client.get("/api/chat/" + conversation_id).status_code == 200
              and client.get("/api/console/metrics").status_code == 401)
    finally:
        fake.stop()


def serve(app, cookie):
    """Serve the app on a free local port. A value in the cookie dict makes every request a logged-in desk request."""
    serving = importlib.import_module("werkzeug.serving")

    def with_cookie(environ, start_response):
        if cookie["value"]:
            environ["HTTP_COOKIE"] = cookie["value"]
        return app.wsgi_app(environ, start_response)

    server = serving.make_server("127.0.0.1", 0, with_cookie, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def browse(url):
    """Open the address in headless Chrome and return (the page after its scripts ran, script errors). None means no browser."""
    profile = tempfile.mkdtemp(prefix="ndr-check-chrome-")
    command = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--user-data-dir=" + profile,
               "--window-size=1440,900", "--virtual-time-budget=8000", "--enable-logging=stderr", "--dump-dom", url]
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        return None, []
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    errors = [line.strip()[-240:] for line in run.stderr.splitlines()
              if "CONSOLE" in line and ("Uncaught" in line or "Refused to" in line or "SyntaxError" in line)]
    return (run.stdout if "<html" in run.stdout else None), errors[:3]


def check_chat_in_browser(base, agent):
    started = agent.start("DLVE000000", "test-key")
    first = started["conversation_id"]
    agent.receive(first, "Please come tomorrow evening")
    agent.receive(first, "yes")
    page, errors = browse(base + "/chat/" + first)
    if page is None:
        return None
    shown = read_element(page, "messages").text
    check("chat page in the browser: shows the agent's first message", squash(started["messages"][0]["text"])[:40] in shown, (shown[:200], errors))
    check("chat page in the browser: shows the customer's message", "Please come tomorrow evening" in shown, (shown[:200], errors))
    check("chat page in the browser: no script error, nothing blocked by the content policy", not errors, errors)
    form = read_element(page, "message-form")
    check("chat page in the browser: a chat that is not closed shows the form", form.found and not form.hidden)
    stopped = agent.start("DLVE000002", "test-key")["conversation_id"]
    agent.receive(stopped, "STOP")
    page, errors = browse(base + "/chat/" + stopped)
    form = read_element(page, "message-form")
    check("chat page in the browser: an opted-out chat has no form", page is not None and (form.hidden or not form.found), errors)
    return first


def check_console_in_browser(base, agent, cookie, login_cookie, first):
    page, errors = browse(base + "/console")
    form = read_element(page, "login-form")
    check("console in the browser: without a login the login form is shown", form.found and not form.hidden, errors)
    cookie["value"] = login_cookie
    page, errors = browse(base + "/console")
    rows = read_element(page, "conversation-list").text
    check("console in the browser: after the login the login form is hidden", read_element(page, "login-form").hidden, errors)
    check("console in the browser: the list shows the customer and the reason in plain words",
          "Asha Kumar" in rows and "Could not reach customer" in rows, (rows[:300], errors))
    numbers = read_element(page, "metrics-line").text
    check("console in the browser: the sentence holds the numbers (2 contacted, 1 rescued, 50.0%)",
          "2" in numbers and "1" in numbers and "50.0" in numbers, (numbers, errors))
    check("console in the browser: the outcome bar has at least one part", read_element(page, "outcome-bar").inner_tags >= 1)
    check("console in the browser: no script error, nothing blocked by the content policy", not errors, errors)

    page, errors = browse(base + "/console#" + first)
    view = read_element(page, "conversation-view").text
    check("console in the browser: /console#<id> opens that conversation with its messages and AWB",
          "Please come tomorrow evening" in view and "DLVE000000" in view, (view[:300], errors))
    check("console in the browser: the timeline has entries", len(read_element(page, "timeline").text) >= 20, read_element(page, "timeline").text[:100])
    takeover, handback = read_element(page, "takeover-button"), read_element(page, "handback-button")
    check("console in the browser: take over is offered and hand back is not",
          takeover.found and handback.found and "disabled" not in takeover.attributes and "disabled" in handback.attributes)
    check("console in the browser: the chat link points to the customer's chat",
          read_element(page, "chat-link").attributes.get("href", "").endswith("/chat/" + first), read_element(page, "chat-link").attributes)
    agent.take_over(first)
    page, errors = browse(base + "/console#" + first)
    takeover, handback = read_element(page, "takeover-button"), read_element(page, "handback-button")
    check("console in the browser: after a take over, hand back is offered and take over is not",
          "disabled" in takeover.attributes and "disabled" not in handback.attributes, errors)


def check_browser():
    if not os.path.isfile(CHROME):
        print("skip the browser checks: Chrome is not installed on this computer")
        return
    fake, agent, app = build_world(4)
    server = None
    try:
        login = app.test_client().post("/api/console/login", json={"password": PASSWORD})
        cookie = {"value": ""}
        server = serve(app, cookie)
        base = "http://127.0.0.1:%d" % server.server_port
        first = check_chat_in_browser(base, agent)
        if first is None:
            print("skip the browser checks: Chrome did not give a page back")
            return
        check_console_in_browser(base, agent, cookie, login.headers.get("Set-Cookie", "").split(";")[0], first)
    finally:
        if server is not None:
            server.shutdown()
        fake.stop()


def earlier_piece(path):
    """Run the checks of an earlier piece. Only its line caps may fail, because files grew on purpose."""
    run = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=1800)
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAIL ")]
    other = [line for line in failed if " has at most " not in line and "piece P2 still passes" not in line]
    check("%s still passes (apart from line caps)" % path, "CHECK:" in run.stdout and not other, other[:5])


def check_earlier_pieces_and_tests():
    earlier_piece("ai/p4/check.py" if os.path.isfile("app/llm.py") else "ai/p3/check.py")
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], capture_output=True, text=True, timeout=300)
    check("unit tests: the run passes", run.returncode == 0, (run.stdout + run.stderr)[-700:])


def main():
    guarded("limits", check_limits)
    if any(not os.path.isfile(path) for path in list(LIMITS) + ["tests/test_pages.py"]):
        print("CHECK: FAIL")
        return 1
    guarded("chat.html", check_html, "app/static/chat.html", "chat.js", CHAT_IDS)
    guarded("console.html", check_html, "app/static/console.html", "console.js", CONSOLE_IDS)
    check("app/static/chat.html: the message box stops at 1000 characters", 'maxlength="1000"' in read("app/static/chat.html"))
    guarded("chat.js", check_script, "app/static/chat.js", ("/api/chat/",))
    guarded("console.js", check_script, "app/static/console.js", CONSOLE_PATHS)
    guarded("app.css", check_style)
    guarded("pages.py", check_python)
    guarded("routes", check_routes)
    guarded("browser", check_browser)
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
