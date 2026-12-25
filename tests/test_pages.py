"""Tests of the chat page and the ops console with Flask's test client."""

import datetime
import unittest
from unittest import mock

from app.metrics import compute_metrics
from tests.test_web import SETTINGS, UNKNOWN, WebTestCase
from app.web import create_app


class PagesTestCase(WebTestCase):
    """The conversation of the web tests, and a client for the pages."""

    def log_in_desk(self):
        """Log in through the form."""
        return self.client.post("/console/login", data={"password": "desk-password"})

    def page(self, path, status=200):
        """Fetch a page, check its status and its headers, and return its text."""
        response = self.client.get(path)
        self.assertEqual(response.status_code, status)
        self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.get_data(as_text=True)


class ChatPagesTest(PagesTestCase):
    """The customer's side."""

    def test_chat_page(self):
        """The frame and the form are there."""
        page = self.page("/chat/" + self.conversation_id)
        self.assertIn('id="message-form"', page)
        self.assertIn("/chat/%s/messages#newest" % self.conversation_id, page)

    def test_messages_frame_escapes_html(self):
        """A stranger's HTML is shown as text."""
        self.agent.receive(self.conversation_id, "<b>bold</b>")
        page = self.page("/chat/%s/messages" % self.conversation_id)
        self.assertIn("&lt;b&gt;bold", page)
        self.assertNotIn("<b>bold", page)
        self.assertIn('id="newest"', page)

    def test_send_stores_only_a_sensible_message(self):
        """Empty and too long texts store nothing."""
        path = "/chat/%s/send" % self.conversation_id
        for text in ("", "   ", "x" * 1001):
            self.assertEqual(self.client.post(path, data={"text": text}).status_code, 303)
        self.assertEqual(len(self.agent.conversation(self.conversation_id)["messages"]), 1)
        self.client.post(path, data={"text": "tomorrow evening"})
        self.assertEqual(len(self.agent.conversation(self.conversation_id)["messages"]), 3)

    def test_a_bug_hands_over_to_the_desk(self):
        """The customer still gets the page."""
        with mock.patch.object(self.agent, "_answer", side_effect=KeyError("private words")):
            with self.assertLogs("pages", "ERROR") as logs:
                response = self.client.post("/chat/%s/send" % self.conversation_id, data={"text": "hi"})
        self.assertEqual(response.status_code, 303)
        self.assertNotIn("private words", " ".join(logs.output))
        self.assertEqual(self.agent.conversation(self.conversation_id)["state"], "needs_human")

    def test_closed_chat_has_no_form(self):
        """After a STOP there is one line instead."""
        self.agent.receive(self.conversation_id, "STOP")
        page = self.page("/chat/" + self.conversation_id)
        self.assertNotIn('id="message-form"', page)
        self.assertIn("This chat is closed.", page)

    def test_unknown_chat(self):
        """The 404 page, for reading and for sending."""
        self.assertIn("Not found", self.page("/chat/" + UNKNOWN, 404))
        self.page("/chat/%s/messages" % UNKNOWN, 404)
        self.assertEqual(self.client.post("/chat/%s/send" % UNKNOWN, data={"text": "hi"}).status_code, 404)


class ConsolePagesTest(PagesTestCase):
    """The desk's side."""

    def test_login_guard(self):
        """Every console page sends a stranger to the login."""
        for path in ("/console", "/console/list", "/console/c/" + self.conversation_id,
                     "/console/c/%s/thread" % self.conversation_id):
            self.assertEqual(self.client.get(path).headers["Location"], "/console/login")
        response = self.client.post("/console/c/%s/takeover" % self.conversation_id)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.agent.conversation(self.conversation_id)["state"], "open")

    def test_login_logout_and_home(self):
        """Wrong, right and out again."""
        self.assertEqual(self.client.get("/").headers["Location"], "/console")
        self.assertIn('id="login-form"', self.page("/console/login"))
        self.assertEqual(self.client.post("/console/login", data={"password": "no"}).status_code, 401)
        self.assertEqual(self.log_in_desk().status_code, 303)
        self.assertEqual(self.client.post("/console/logout").headers["Location"], "/console/login")
        self.assertEqual(self.client.get("/console").status_code, 302)

    def test_origin_guard(self):
        """Another site cannot press a button, this site can."""
        self.log_in_desk()
        path = "/console/c/%s/takeover" % self.conversation_id
        for origin in ("https://evil.example", "null"):
            self.assertEqual(self.client.post(path, headers={"Origin": origin}).status_code, 403)
        self.assertEqual(self.client.post(path, headers={"Origin": "http://localhost"}).status_code, 303)

    def test_console_keeps_filters(self):
        """The frame asks for the same list."""
        self.log_in_desk()
        page = self.page("/console?state=open&q=a+b")
        self.assertIn("/console/list?state=open&amp;q=a+b", page)
        self.assertIn('id="test-ndr-form"', page)

    def test_list_and_scope(self):
        """The demo scope hides other tenants."""
        other = dict(self.tms._ndr_events[1], ndr_id="NDRX1", awb="OTHERAWB")
        other_id = self.agent.start_with_ndr(other, "another-key")["conversation_id"]
        self.log_in_desk()
        link = 'href="/console/c/%s"'
        for path in ("/console/list", "/console/list?q=OTHERAWB"):
            self.assertNotIn(link % other_id, self.page(path))
        self.assertIn(link % self.conversation_id, self.page("/console/list"))
        self.assertIn(link % other_id, self.page("/console/list?scope=all"))
        self.assertIn(link % other_id, self.page("/console/list?q=otherawb&scope=all"))

    def test_search_ignores_spaces_around_the_text(self):
        """A pasted AWB often carries one."""
        self.log_in_desk()
        page = self.page("/console/list?q=%20AWB1%20")
        self.assertIn('href="/console/c/%s"' % self.conversation_id, page)

    def test_without_a_name_the_awb_is_shown(self):
        """In the list, the title and the heading."""
        item = dict(self.tms._ndr_events[1], ndr_id="NDRX2", awb="NONAMEAWB", customer={"name": ""})
        made = self.agent.start_with_ndr(item, "test-key")["conversation_id"]
        self.log_in_desk()
        self.assertIn("NONAMEAWB", self.page("/console/list"))
        page = self.page("/console/c/" + made)
        self.assertIn("<title>NONAMEAWB - Ops console</title>", page)
        self.assertIn("<h1>NONAMEAWB</h1>", page)

    def test_later_day_reason(self):
        """The code that the TMS sends is named and can be filtered."""
        item = dict(self.tms._ndr_events[1], reason_code="FUTURE_DELIVERY_REQUESTED")
        made = self.agent.start_with_ndr(item, "test-key")["conversation_id"]
        self.log_in_desk()
        page = self.page("/console/list?reason_code=FUTURE_DELIVERY_REQUESTED")
        self.assertIn('href="/console/c/%s"' % made, page)
        self.assertIn("Asked for a later day", page)
        self.assertIn('value="FUTURE_DELIVERY_REQUESTED"', self.page("/console"))

    def test_search_reaches_past_the_shown_rows(self):
        """An old conversation is found, and a cut list says that it was cut."""
        self.moment += datetime.timedelta(minutes=1)
        self.agent.start("AWB2", "test-key")
        self.log_in_desk()
        with mock.patch("app.pages.MAX_ROWS", 1):
            self.assertIn("Only the newest", self.page("/console/list"))
            self.assertIn('href="/console/c/%s"' % self.conversation_id, self.page("/console/list?q=AWB1"))

    def test_empty_states(self):
        """No conversations and no match are told apart."""
        self.log_in_desk()
        self.assertIn("No conversation matches", self.page("/console/list?q=zzzz"))
        self.agent.database.execute("DELETE FROM conversations")
        for path in ("/console/list", "/console/list?scope=all"):
            page = self.page(path)
            self.assertIn("so the list is empty", page)
            self.assertNotIn("No conversation matches", page)

    def test_new_ndr_numbers(self):
        """Only deliveries that failed after the first conversation count, and no time means not new."""
        def numbers():
            got = compute_metrics(self.agent.database)
            return got["new_ndrs"], got["contacted_in_30_min"], got["contacted_in_30_min_percent"]

        def add(ndr_id, attempted_at):
            item = dict(self.tms._ndr_events[1], ndr_id=ndr_id, awb=ndr_id, attempted_at=attempted_at)
            self.agent.start_with_ndr(item, "test-key")

        self.assertEqual(numbers(), (0, 0, None))
        self.moment += datetime.timedelta(hours=1)  # now 05:30 UTC, live since 04:30
        add("NDRNONE", None)
        self.assertEqual(numbers(), (0, 0, None))
        add("NDRQUICK", "2026-12-25T05:20:00.000Z")
        add("NDRSLOW", "2026-12-25T04:40:00.000Z")
        self.assertEqual(numbers(), (2, 1, 50.0))
        self.log_in_desk()
        self.assertIn("50.0%", self.page("/console/list"))

    def test_retry_button(self):
        """Offered only when a write with a key is waiting."""
        self.log_in_desk()
        path = "/console/c/" + self.conversation_id
        self.agent.receive(self.conversation_id, "tomorrow evening")
        self.assertNotIn('id="retry-button"', self.page(path))
        self.tms.fail_next(40)
        self.agent.receive(self.conversation_id, "yes")
        self.assertIn('id="retry-button"', self.page(path))
        self.tms.fail_next(0)
        self.client.post(path + "/retry")
        self.assertNotIn('id="retry-button"', self.page(path))

    def test_desk_message_needs_a_take_over(self):
        """An old page cannot write after the conversation was handed back."""
        self.log_in_desk()
        path = "/console/c/" + self.conversation_id
        response = self.client.post(path + "/message", data={"text": "Hello"})
        self.assertIn("note=not_with_desk", response.headers["Location"])
        self.assertIn("take over the conversation first", self.page(response.headers["Location"]))
        self.assertEqual(len(self.agent.conversation(self.conversation_id)["messages"]), 1)

    def test_second_take_over_adds_nothing(self):
        """A double click leaves one event."""
        self.log_in_desk()
        for _ in range(2):
            self.client.post("/console/c/%s/takeover" % self.conversation_id)
        kinds = [event["kind"] for event in self.agent.conversation(self.conversation_id)["events"]]
        self.assertEqual(kinds.count("HUMAN_TAKEOVER"), 1)

    def test_login_leaves_the_frame(self):
        """A login inside a frame loads the console in the whole window."""
        self.assertIn('target="_top"', self.page("/console/login"))

    def test_numbers(self):
        """The sentence and the bar."""
        self.agent.receive(self.conversation_id, "tomorrow evening")
        self.agent.receive(self.conversation_id, "yes")
        self.log_in_desk()
        page = self.page("/console/list")
        self.assertIn("100.0%", page)
        self.assertIn("Message fees are not set", page)
        self.assertIn("<rect", page)

    def test_new_metric_keys(self):
        """The fee counts for every message of the agent and the desk."""
        got = compute_metrics(self.agent.database, message_fee_inr=0.25)
        self.assertEqual((got["messages_sent"], got["channel_cost_inr"]), (1, 0.25))
        self.assertIsNone(got["cost_inr_per_rescued"])
        self.assertEqual(compute_metrics(self.agent.database, tenant="nobody")["conversations"], 0)

    def test_buttons_and_desk_message(self):
        """Take over, write, hand back."""
        self.log_in_desk()
        path = "/console/c/" + self.conversation_id
        self.assertIn('id="takeover-button"', self.page(path))
        self.client.post(path + "/takeover")
        self.assertIn('id="desk-message-form"', self.page(path))
        self.client.post(path + "/message", data={"text": "Hello from the desk"})
        thread = self.page(path + "/thread")
        self.assertIn("Support team", thread)
        self.assertIn("HUMAN_TAKEOVER", thread)
        self.client.post(path + "/handback")
        self.assertEqual(self.agent.conversation(self.conversation_id)["state"], "open")
        self.assertEqual(self.client.post(path + "/retry").status_code, 303)

    def test_desk_message_after_stop(self):
        """The page says why nothing was sent."""
        self.agent.receive(self.conversation_id, "STOP")
        self.log_in_desk()
        path = "/console/c/" + self.conversation_id
        response = self.client.post(path + "/message", data={"text": "Hello"})
        self.assertIn("note=opted_out", response.headers["Location"])
        self.assertIn("opted out of messages", self.page(response.headers["Location"]))

    def test_unknown_conversation(self):
        """The 404 page, also for a button."""
        self.log_in_desk()
        self.page("/console/c/" + UNKNOWN, 404)
        self.page("/console/c/%s/thread" % UNKNOWN, 404)
        self.assertEqual(self.client.post("/console/c/%s/takeover" % UNKNOWN).status_code, 404)

    def test_test_ndr_form(self):
        """It opens the new conversation, or says what went wrong."""
        self.log_in_desk()
        body = {"reason_code": "ADDRESS_ISSUE", "language": "en", "customer_name": "New Person"}
        self.assertIn("/console/c/c", self.client.post("/console/test-ndr", data=body).headers["Location"])
        self.tms.fail_next(20)
        response = self.client.post("/console/test-ndr", data=body)
        self.assertIn("note=unreachable", response.headers["Location"])
        for key, note in ((None, "no_demo_key"), ("wrong-key", "key_refused")):
            self.tms.fail_next(0)
            client = create_app(self.agent, dict(SETTINGS, demo_tms_api_key=key)).test_client()
            client.post("/console/login", data={"password": "desk-password"})
            self.assertIn(note, client.post("/console/test-ndr", data=body).headers["Location"])


if __name__ == "__main__":
    unittest.main()
