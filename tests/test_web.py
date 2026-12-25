"""Tests of the web API with Flask's test client, the fake TMS and a fake clock."""

import datetime
import threading
import unittest
from unittest import mock

from app.agent import Agent
from app.db import Database
from app.tms_client import RateLimiter, TmsClient
from app.web import create_app
from tests.fake_tms import FakeTms
from tests.test_agent import ndr

UNKNOWN = "c0000000000000000"
SETTINGS = {
    "eval_hooks": True, "console_password": "desk-password", "secret_key": "test-secret",
    "internal_token": "scheduler-token", "demo_tms_api_key": "test-key", "poll_max_new": 20, "poll_max_pages": 3,
}
TOKEN_HEADER = {"X-Internal-Token": "scheduler-token"}


class WebTestCase(unittest.TestCase):
    """A fake TMS, an agent and an app for every test."""

    def setUp(self):
        """Wire everything together on Friday 10:00 IST and start one conversation."""
        self.moment = datetime.datetime(2026, 12, 25, 4, 30, tzinfo=datetime.timezone.utc)
        events = [ndr(1, "9811111111"), ndr(2, "9822222222")]
        self.tms = FakeTms(events, today=lambda: datetime.date(2026, 12, 25))
        base_url = self.tms.start()
        self.addCleanup(self.tms.stop)
        limiter = RateLimiter(limit=100000, reserve=0)
        self.agent = Agent(Database("sqlite:///:memory:"), lambda key: TmsClient(
            key, base_url=base_url, limiter=limiter, sleep=lambda seconds: None), now=lambda: self.moment)
        self.client = self.make_client()
        self.conversation_id = self.agent.start("AWB1", "test-key")["conversation_id"]

    def make_client(self, **changes):
        """Build an app with changed settings and return its test client."""
        return create_app(self.agent, dict(SETTINGS, **changes)).test_client()

    def log_in(self, client=None):
        """Log the desk in."""
        (client or self.client).post("/api/console/login", json={"password": "desk-password"})

    def assert_error(self, response, status, code):
        """Check the status, the code and the shape of an error answer."""
        self.assertEqual(response.status_code, status)
        self.assertEqual(set(response.get_json()["error"]), {"code", "message"})
        self.assertEqual(response.get_json()["error"]["code"], code)


class HookAndChatTest(WebTestCase):
    """The health route, the contest hooks and the customer chat."""

    def start(self, awb="AWB2", api_key="test-key"):
        """Call the start hook."""
        return self.client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": api_key})

    def test_health(self):
        """Cloud Run gets its answer."""
        self.assertEqual(self.client.get("/healthz").get_json(), {"ok": True})

    def test_start_hook_answers_exactly_id_and_messages(self):
        """No extra keys."""
        answer = self.start().get_json()
        self.assertEqual(set(answer), {"conversation_id", "messages"})
        self.assertEqual(set(answer["messages"][0]), {"text"})

    def test_message_hook_writes_before_it_answers(self):
        """The booking is in the TMS when the answer arrives."""
        path = "/api/eval/conversations/%s/messages" % self.conversation_id
        self.client.post(path, json={"text": "tomorrow evening"})
        answer = self.client.post(path, json={"text": "yes"}).get_json()
        self.assertEqual(set(answer), {"messages"})
        self.assertEqual(self.tms.shipment("AWB1")["status"], "REATTEMPT_SCHEDULED")

    def test_hooks_can_be_switched_off(self):
        """Both hooks are then not there."""
        client = self.make_client(eval_hooks=False)
        self.assert_error(client.post("/api/eval/conversations", json={}), 404, "NOT_FOUND")
        path = "/api/eval/conversations/%s/messages" % self.conversation_id
        self.assert_error(client.post(path, json={"text": "hi"}), 404, "NOT_FOUND")

    def test_bad_bodies(self):
        """Not an object, a missing field, an empty field or an impossible key."""
        path = "/api/eval/conversations"
        self.assert_error(self.client.post(path, data="hello"), 400, "BAD_REQUEST")
        self.assert_error(self.client.post(path, json=["a"]), 400, "BAD_REQUEST")
        self.assert_error(self.client.post(path, json={"awb": "AWB2"}), 400, "BAD_REQUEST")
        self.assert_error(self.start(awb=""), 400, "BAD_REQUEST")
        self.assert_error(self.start(awb="\ud800"), 400, "BAD_REQUEST")
        self.assert_error(self.start(api_key="two words"), 400, "BAD_REQUEST")
        self.assert_error(self.client.post("/internal/tick", json=[1], headers=TOKEN_HEADER), 400, "BAD_REQUEST")

    def test_unknown_awb(self):
        """The TMS has no such NDR."""
        self.assert_error(self.start(awb="NOPE"), 404, "NDR_NOT_FOUND")

    def test_wrong_tms_key(self):
        """A 401 of the TMS is passed on as such."""
        self.assert_error(self.start(api_key="wrong-key"), 401, "TMS_UNAUTHORIZED")

    def test_tms_down(self):
        """Other TMS failures are a 502."""
        self.tms.fail_next(20)
        self.assert_error(self.start(), 502, "TMS_UNAVAILABLE")

    def test_unknown_conversation_and_empty_text(self):
        """The message hook refuses both."""
        unknown = "/api/eval/conversations/%s/messages" % UNKNOWN
        self.assert_error(self.client.post(unknown, json={"text": "hi"}), 404, "CONVERSATION_NOT_FOUND")
        path = "/api/eval/conversations/%s/messages" % self.conversation_id
        self.assert_error(self.client.post(path, json={"text": "  "}), 400, "BAD_REQUEST")

    def test_chat_view(self):
        """The customer sees messages, not the timeline."""
        answer = self.client.get("/api/chat/" + self.conversation_id).get_json()
        self.assertEqual(set(answer), {"conversation_id", "brand", "state", "messages"})
        self.assertEqual(set(answer["messages"][0]), {"sender", "text", "at"})
        self.assert_error(self.client.get("/api/chat/" + UNKNOWN), 404, "CONVERSATION_NOT_FOUND")

    def test_chat_message_and_its_length_limit(self):
        """1000 characters are fine, 1001 are not."""
        path = "/api/chat/%s/messages" % self.conversation_id
        self.assertEqual(len(self.client.post(path, json={"text": "x" * 1000}).get_json()["messages"]), 1)
        self.assert_error(self.client.post(path, json={"text": "x" * 1001}), 400, "BAD_REQUEST")
        self.assert_error(self.client.post(path, json={"text": ""}), 400, "BAD_REQUEST")
        unknown = "/api/chat/%s/messages" % UNKNOWN
        self.assert_error(self.client.post(unknown, json={"text": "hi"}), 404, "CONVERSATION_NOT_FOUND")

    def test_framework_errors_are_json(self):
        """Unknown route, wrong method and a huge body."""
        self.assert_error(self.client.get("/nothing"), 404, "NOT_FOUND")
        self.assert_error(self.client.post("/healthz"), 405, "METHOD_NOT_ALLOWED")
        response = self.client.post("/api/eval/conversations", data="x" * 70000)
        self.assert_error(response, 413, "REQUEST_ENTITY_TOO_LARGE")

    def test_a_bug_is_json_without_details(self):
        """The message of the exception reaches neither the answer nor the log."""
        with mock.patch.object(self.agent, "conversation", side_effect=KeyError("private words")):
            with self.assertLogs("web", "ERROR") as logs:
                response = self.client.get("/api/chat/" + self.conversation_id)
        self.assert_error(response, 500, "INTERNAL")
        self.assertNotIn("private words", response.get_data(as_text=True) + " ".join(logs.output))


class ConsoleTest(WebTestCase):
    """The ops console."""

    def path(self, action=""):
        """Return the console path of the conversation."""
        return "/api/console/conversations/" + self.conversation_id + action

    def test_every_console_route_needs_a_login(self):
        """One guard covers them all."""
        app = create_app(self.agent, SETTINGS)
        client = app.test_client()
        for rule in app.url_map.iter_rules():
            if not rule.rule.startswith("/api/console/") or rule.rule == "/api/console/login":
                continue
            path = rule.rule.replace("<conversation_id>", self.conversation_id)
            method = "POST" if "POST" in rule.methods else "GET"
            self.assert_error(client.open(path, method=method), 401, "UNAUTHORIZED")

    def test_wrong_password(self):
        """The session stays logged out."""
        response = self.client.post("/api/console/login", json={"password": "nope"})
        self.assert_error(response, 401, "UNAUTHORIZED")
        self.assert_error(self.client.get("/api/console/metrics"), 401, "UNAUTHORIZED")

    def test_login_and_logout(self):
        """The door opens and closes."""
        self.log_in()
        self.assertEqual(self.client.get("/api/console/metrics").get_json()["conversations"], 1)
        self.assertEqual(self.client.post("/api/console/logout").get_json(), {"ok": True})
        self.assert_error(self.client.get("/api/console/metrics"), 401, "UNAUTHORIZED")

    def test_list_with_filters(self):
        """The filters and the limit work."""
        self.log_in()
        path = "/api/console/conversations"
        self.assertEqual(len(self.client.get(path + "?state=open&brand=Plum").get_json()["conversations"]), 1)
        self.assertEqual(self.client.get(path + "?language=ta").get_json()["conversations"], [])
        self.assertEqual(self.client.get(path + "?reason_code=NONE").get_json()["conversations"], [])
        self.assert_error(self.client.get(path + "?limit=many"), 400, "BAD_REQUEST")

    def test_one_conversation(self):
        """With its timeline and chat link, without the key."""
        self.log_in()
        response = self.client.get(self.path())
        self.assertEqual(response.get_json()["chat_url"], "/chat/" + self.conversation_id)
        self.assertTrue(response.get_json()["events"])
        self.assertNotIn("test-key", response.get_data(as_text=True))
        unknown = self.client.get("/api/console/conversations/" + UNKNOWN)
        self.assert_error(unknown, 404, "CONVERSATION_NOT_FOUND")

    def test_takeover_message_and_handback(self):
        """The desk steps in and out."""
        self.log_in()
        self.assertEqual(self.client.post(self.path("/takeover")).get_json(), {"state": "human"})
        response = self.client.post(self.path("/messages"), json={"text": "Hello from the desk"})
        self.assertEqual(response.get_json(), {"ok": True})
        self.assertEqual(self.agent.conversation(self.conversation_id)["messages"][-1]["sender"], "human")
        self.assertEqual(self.client.post(self.path("/handback")).get_json(), {"state": "open"})

    def test_no_human_message_after_stop(self):
        """An opt-out binds the desk too, and takeover does not undo it."""
        self.log_in()
        self.agent.receive(self.conversation_id, "STOP")
        response = self.client.post(self.path("/messages"), json={"text": "Hello"})
        self.assert_error(response, 409, "OPTED_OUT")
        self.assertEqual(self.client.post(self.path("/takeover")).get_json(), {"state": "opted_out"})

    def test_test_ndr(self):
        """A sandbox NDR gets its conversation."""
        self.log_in()
        body = {"reason_code": "ADDRESS_ISSUE", "language": "ta", "customer_name": "New Person"}
        response = self.client.post("/api/console/test-ndr", json=body)
        answer = response.get_json()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(answer), {"conversation_id", "awb", "chat_url"})
        self.assertEqual(answer["chat_url"], "/chat/" + answer["conversation_id"])
        self.assertEqual(self.agent.conversation(answer["conversation_id"])["awb"], answer["awb"])
        self.assert_error(self.client.post("/api/console/test-ndr", json={}), 400, "BAD_REQUEST")

    def test_without_a_demo_key(self):
        """The button and the poller say why they cannot work."""
        client = self.make_client(demo_tms_api_key=None)
        self.log_in(client)
        self.assert_error(client.post("/api/console/test-ndr", json={}), 400, "NO_DEMO_KEY")
        self.assert_error(client.post("/internal/poll", headers=TOKEN_HEADER), 400, "NO_DEMO_KEY")


class SchedulerTest(WebTestCase):
    """The two routes of the scheduler."""

    def test_token_guard(self):
        """No token and a wrong token are refused."""
        for path in ("/internal/tick", "/internal/poll"):
            self.assert_error(self.client.post(path), 403, "FORBIDDEN")
            self.assert_error(self.client.post(path, headers={"X-Internal-Token": "no"}), 403, "FORBIDDEN")

    def test_tick_sends_the_reminder(self):
        """Half an hour of silence."""
        self.moment += datetime.timedelta(seconds=1801)
        answer = self.client.post("/internal/tick", headers=TOKEN_HEADER).get_json()
        self.assertEqual(answer, {"reminders": 1, "handed_to_ops": 0})

    def test_poll_starts_new_ndrs_once(self):
        """AWB1 already has a conversation, and a second poll finds nothing new."""
        first = self.client.post("/internal/poll", headers=TOKEN_HEADER).get_json()
        second = self.client.post("/internal/poll", headers=TOKEN_HEADER).get_json()
        self.assertEqual(first, {"seen": 2, "started": 1, "skipped": 0, "other_brand": 0, "page": 1})
        self.assertEqual(second, {"seen": 2, "started": 0, "skipped": 0, "other_brand": 0, "page": 1})

    def test_poll_uses_the_pilot_brands(self):
        """A brand outside the pilot gets no conversation."""
        client = self.make_client(pilot_brands=("boAt",))
        answer = client.post("/internal/poll", headers=TOKEN_HEADER).get_json()
        self.assertEqual((answer["started"], answer["other_brand"]), (0, 2))

    def test_health_without_the_z(self):
        """Cloud Run keeps some paths that end in z."""
        self.assertEqual(self.client.get("/health").get_json(), {"ok": True})


class ClockWiringTest(WebTestCase):
    """The clock that create_app starts."""

    def clock(self, **changes):
        """Build an app with an hour between turns, so that only the test takes one."""
        settings = dict(SETTINGS, internal_clock=True, clock_seconds=3600, **changes)
        clock = create_app(self.agent, settings).extensions["ndr_clock"]
        self.addCleanup(clock.stop)
        return clock

    def test_the_clock_is_off_by_default(self):
        """No setting, no clock."""
        self.assertIsNone(create_app(self.agent, SETTINGS).extensions["ndr_clock"])

    def test_the_clock_thread_is_running(self):
        """A clock that is built but not started would do nothing."""
        before = set(threading.enumerate())
        self.clock()
        started = set(threading.enumerate()) - before
        self.assertTrue(any(thread.name == "ndr-clock" and thread.is_alive() for thread in started))

    def test_one_turn_sends_the_reminder_and_polls(self):
        """AWB2 is new to the agent."""
        clock = self.clock()
        self.moment += datetime.timedelta(seconds=1801)
        self.assertEqual((clock.seconds, clock.run_once()), (3600, {"tick": "ok", "poll": "ok"}))
        self.assertEqual(len(self.agent.conversation(self.conversation_id)["messages"]), 2)
        self.assertEqual(len(self.agent.list_conversations()), 2)

    def test_no_poll_without_a_demo_key(self):
        """There is no tenant to poll."""
        self.assertEqual(self.clock(demo_tms_api_key=None).run_once(), {"tick": "ok", "poll": "off"})


class HardeningWebTest(WebTestCase):
    """Cookies, refusals of the TMS, slashes, the fail safe and the retry route."""

    def message_path(self):
        """Return the message hook of the conversation."""
        return "/api/eval/conversations/%s/messages" % self.conversation_id

    def login_cookie(self, **changes):
        """Log in to a fresh app and return the cookie header."""
        response = self.make_client(**changes).post("/api/console/login", json={"password": "desk-password"})
        return response.headers.get("Set-Cookie", "")

    def test_session_cookie_flags(self):
        """Secure only when asked for, the other two always."""
        secure, plain = self.login_cookie(cookie_secure=True), self.login_cookie()
        self.assertIn("Secure", secure)
        self.assertNotIn("Secure", plain)
        for cookie in (secure, plain):
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Lax", cookie)

    def test_refusals_of_the_test_ndr(self):
        """A bad demo key is not a 401, and bad input is a 400."""
        body = {"reason_code": "ADDRESS_ISSUE", "language": "en", "customer_name": "New Person"}
        client = self.make_client(demo_tms_api_key="wrong-key")
        self.log_in(client)
        self.assert_error(client.post("/api/console/test-ndr", json=body), 502, "DEMO_KEY_REFUSED")
        self.log_in()
        self.tms.fail_next(1, status=422)
        self.assert_error(self.client.post("/api/console/test-ndr", json=body), 400, "BAD_REQUEST")

    def test_slash_at_the_end(self):
        """The hooks answer, and the login is still open."""
        response = self.client.post(self.message_path() + "/", json={"text": "tomorrow"})
        self.assertEqual(response.status_code, 200)
        login = self.client.post("/api/console/login/", json={"password": "desk-password"})
        self.assertEqual(login.status_code, 200)

    def test_body_without_a_content_type(self):
        """The text is read all the same."""
        response = self.client.post(self.message_path(), data='{"text": "tomorrow"}')
        self.assertEqual(len(response.get_json()["messages"]), 1)

    def test_a_bug_while_answering_goes_to_the_desk(self):
        """Both message routes answer 200 and log only the type."""
        with mock.patch.object(self.agent, "_answer", side_effect=KeyError("private words")):
            with self.assertLogs("web", "ERROR") as logs:
                first = self.client.post(self.message_path(), json={"text": "hi"})
            second = self.client.post("/api/chat/%s/messages" % self.conversation_id, json={"text": "hi"})
        self.assertEqual((first.status_code, len(first.get_json()["messages"])), (200, 1))
        self.assertEqual((second.status_code, second.get_json()["messages"]), (200, []))
        self.assertNotIn("private words", " ".join(logs.output))
        self.assertEqual(self.agent.conversation(self.conversation_id)["state"], "needs_human")

    def test_retry_route(self):
        """It answers the state, and 404 for an unknown id."""
        self.log_in()
        path = "/api/console/conversations/%s/retry"
        self.assertEqual(self.client.post(path % self.conversation_id).get_json(), {"state": "open"})
        self.assert_error(self.client.post(path % UNKNOWN), 404, "CONVERSATION_NOT_FOUND")


class MainTest(unittest.TestCase):
    """The app built from environment variables."""

    def test_pilot_brands_are_split_at_commas(self):
        """Spaces around a name and empty names are dropped."""
        environment = {"DATABASE_URL": "sqlite:///:memory:", "CONSOLE_PASSWORD": "p", "SECRET_KEY": "s",
                       "INTERNAL_TOKEN": "t"}
        with mock.patch.dict("os.environ", environment, clear=True):
            from app.main import _web_settings
        settings = _web_settings(dict(environment, PILOT_BRANDS=" Plum , boAt,, "))
        self.assertEqual(settings["pilot_brands"], ("Plum", "boAt"))
        self.assertEqual(_web_settings(environment)["pilot_brands"], ())

    def test_the_clock_settings(self):
        """Off and 60 seconds by default, and a pause of nothing is refused."""
        environment = {"DATABASE_URL": "sqlite:///:memory:", "CONSOLE_PASSWORD": "p", "SECRET_KEY": "s",
                       "INTERNAL_TOKEN": "t"}
        with mock.patch.dict("os.environ", environment, clear=True):
            from app.main import _web_settings
        plain = _web_settings(environment)
        self.assertEqual((plain["internal_clock"], plain["clock_seconds"]), (False, 60))
        chosen = _web_settings(dict(environment, INTERNAL_CLOCK="1", CLOCK_SECONDS="90"))
        self.assertEqual((chosen["internal_clock"], chosen["clock_seconds"]), (True, 90))
        with self.assertRaises(RuntimeError):
            _web_settings(dict(environment, CLOCK_SECONDS="0"))

    def test_values_from_the_environment_are_stripped(self):
        """A secret store often adds a line break."""
        environment = {
            "DATABASE_URL": "sqlite:///:memory:\n", "CONSOLE_PASSWORD": "desk-password\n", "SECRET_KEY": "secret\n",
            "INTERNAL_TOKEN": "scheduler-token \n", "COOKIE_SECURE": "1\n",
        }
        # Importing app.main builds an app from the environment of the process, so it needs these too.
        with mock.patch.dict("os.environ", environment, clear=True):
            from app.main import build_app
            client = build_app(environment).test_client()
        login = client.post("/api/console/login", json={"password": "desk-password"})
        self.assertEqual(login.status_code, 200)
        self.assertIn("Secure", login.headers["Set-Cookie"])
        self.assertEqual(client.post("/internal/tick", headers=TOKEN_HEADER).status_code, 200)


if __name__ == "__main__":
    unittest.main()
