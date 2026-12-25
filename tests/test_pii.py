"""Tests of masking and phone hashing."""

import unittest

from app import pii


class PiiTest(unittest.TestCase):
    """Nothing personal survives masking."""

    def test_email_phone_and_number(self):
        """Each kind gets its own mark."""
        masked = pii.mask("a.b@x.com +91 9876543210 pin 560038")
        self.assertEqual(masked, "[EMAIL] [PHONE] pin [NUMBER]")

    def test_names_as_whole_words(self):
        """A name is hidden in any case, but not inside another word."""
        masked = pii.mask("KAVYA and Kavyanjali", names=["Kavya Sharma"])
        self.assertEqual(masked, "[NAME] and Kavyanjali")

    def test_ordinary_text_is_unchanged(self):
        """Short numbers and words stay."""
        self.assertEqual(pii.mask("flat 302 tomorrow"), "flat 302 tomorrow")

    def test_hash_phone(self):
        """Spaces do not change the hash."""
        self.assertEqual(pii.hash_phone("98765 43210"), pii.hash_phone("9876543210"))
        self.assertEqual(len(pii.hash_phone("9876543210")), 64)
