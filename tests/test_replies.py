"""Tests of the templates."""

import datetime
import unittest

from app import replies

BANNED = ("discount", "refund", "cashback", "free delivery", "offer", "chhoot", "छूट", "रिफंड", "डिस्काउंट",
          "தள்ளுபடி", "பணம் திரும்ப")


class RepliesTest(unittest.TestCase):
    """Every key exists in every language and promises nothing."""

    def test_complete_and_short(self):
        """Four languages each, within the length limit."""
        for key, texts in replies.TEMPLATES.items():
            self.assertEqual(set(texts), set(replies.LANGUAGES), key)
            for text in texts.values():
                self.assertLessEqual(len(text), 320, key)

    def test_no_banned_words(self):
        """Nobody may promise money."""
        for key, texts in replies.TEMPLATES.items():
            for text in texts.values():
                self.assertFalse([word for word in BANNED if word in text.lower()], key)

    def test_unknown_language_is_english(self):
        """A safe default."""
        self.assertEqual(replies.render("handoff", "fr"), replies.render("handoff", "en"))

    def test_missing_value(self):
        """No half filled message."""
        with self.assertRaises(KeyError):
            replies.render("confirm_address", "en", line1="Flat 1")

    def test_no_amount(self):
        """A missing amount is left out, not printed."""
        for language in replies.LANGUAGES:
            self.assertNotIn("None", replies.render("confirm_prepaid", language, amount=None))

    def test_no_name(self):
        """The greeting closes up when there is no name."""
        for language in replies.LANGUAGES:
            text = replies.render("reminder", language, name="", brand="Plum")
            self.assertNotIn(" ,", text)
            self.assertNotIn("  ", text)

    def test_changed_wording(self):
        """Plain landmark, uninflected pincode and the nearest day."""
        joined = "\n".join(text for texts in replies.TEMPLATES.values() for text in texts.values())
        self.assertNotIn("पास की पहचान", joined)
        self.assertNotIn("பின்கோடை", joined)
        self.assertIn("nearest day we can deliver", replies.TEMPLATES["date_alternative"]["en"])

    def test_the_reason_code_of_the_tms_has_its_own_opener(self):
        """Both spellings of a later delivery."""
        for code in ("FUTURE_DELIVERY_REQUESTED", "FUTURE_DELIVERY"):
            self.assertEqual(replies.opener_key(code), "open_future_delivery")

    def test_day_and_slot_text(self):
        """Names follow the language."""
        saturday = datetime.date(2026, 12, 26)
        self.assertEqual(replies.day_text(saturday, "en"), "Sat 26 Dec")
        self.assertEqual(replies.day_text(saturday, "hi"), "शनिवार 26 दिसंबर")
        self.assertEqual(replies.slot_text("evening", "ta"), "மாலை")
