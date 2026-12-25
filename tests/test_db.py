"""Tests of the database layer on SQLite."""

import unittest

from app import db
from app.db import Database

INSERT = "INSERT INTO opt_outs (phone_hash, created_at) VALUES (?, ?) ON CONFLICT (phone_hash) DO NOTHING"


class DatabaseTest(unittest.TestCase):
    """Schema and the four methods."""

    def setUp(self):
        """Start with an empty database."""
        self.database = Database("sqlite:///:memory:")
        self.database.create_schema()

    def test_schema_can_be_created_again(self):
        """A restart must not fail."""
        self.database.create_schema()
        self.assertEqual(self.database.one("SELECT COUNT(*) AS total FROM conversations"), {"total": 0})

    def test_execute_counts_changed_rows(self):
        """The second insert changes nothing."""
        self.assertEqual(self.database.execute(INSERT, ("abc", "now")), 1)
        self.assertEqual(self.database.execute(INSERT, ("abc", "now")), 0)

    def test_query_returns_dicts(self):
        """Rows are plain dicts."""
        self.database.execute(INSERT, ("abc", "now"))
        self.assertEqual(self.database.query("SELECT phone_hash FROM opt_outs"), [{"phone_hash": "abc"}])

    def test_one_without_a_row(self):
        """None means not found."""
        self.assertIsNone(self.database.one("SELECT * FROM opt_outs WHERE phone_hash = ?", ("zzz",)))

    def test_an_old_table_gets_the_new_column(self):
        """A database of an earlier version keeps working."""
        self.database.execute("ALTER TABLE conversations DROP COLUMN attempted_at")
        self.database.create_schema()
        self.assertEqual(self.database.query("SELECT attempted_at FROM conversations"), [])

    def test_empty_phone_hash_is_never_opted_out(self):
        """Customers without a phone share nothing."""
        db.add_opt_out(self.database, "", "now")
        self.assertFalse(db.is_opted_out(self.database, ""))
        self.assertEqual(self.database.query("SELECT phone_hash FROM opt_outs"), [])

    def test_unknown_url(self):
        """A wrong URL fails at once."""
        with self.assertRaises(ValueError):
            Database("mysql://somewhere")
