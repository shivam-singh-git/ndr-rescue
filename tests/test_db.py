"""Tests of the database layer on SQLite."""

import sys
import unittest
from unittest import mock

from app import db
from app.db import Database

INSERT = "INSERT INTO opt_outs (phone_hash, created_at) VALUES (?, ?) ON CONFLICT (phone_hash) DO NOTHING"


class Lost(Exception):
    """Stands in for the error of psycopg when the server has gone away."""


class FakeConnection:
    """A connection that fails as many times as it is told."""

    def __init__(self, failures=0):
        """Start open and whole."""
        self.closed = False
        self.broken = False
        self.failures = failures
        self.rowcount = 1
        self.statements = []

    def execute(self, sql, parameters=()):
        """Fail, or record the statement and act as its own cursor."""
        if self.failures:
            self.failures -= 1
            raise Lost("gone")
        self.statements.append(sql)
        return self

    def close(self):
        """Close like the real one."""
        self.closed = True


class ReconnectTest(unittest.TestCase):
    """A dropped PostgreSQL connection."""

    def open(self, *connections):
        """Return a database that gets these connections one after the other."""
        connect = mock.patch.object(db, "_connect_postgresql", side_effect=list(connections))
        errors = mock.patch.object(db, "_connection_errors", return_value=(Lost,))
        connect.start()
        errors.start()
        self.addCleanup(connect.stop)
        self.addCleanup(errors.stop)
        return Database("postgresql://user:secretpw@host/name")

    def test_a_lost_connection_is_reopened_and_logged(self):
        """The statement runs once more, and the URL stays out of the log."""
        second = FakeConnection()
        database = self.open(FakeConnection(failures=1), second)
        with self.assertLogs("db", "WARNING") as logs:
            self.assertEqual(database.execute("DELETE FROM t WHERE n = ?", (1,)), 1)
        self.assertEqual(second.statements, ["DELETE FROM t WHERE n = %s"])
        self.assertEqual(logs.output, ["WARNING:db:database connection reopened"])

    def test_a_closed_or_broken_connection_is_replaced_first(self):
        """Nothing is sent over it."""
        for attribute in ("closed", "broken"):
            first, second = FakeConnection(), FakeConnection()
            database = self.open(first, second)
            setattr(first, attribute, True)
            database.execute("DELETE FROM t")
            self.assertEqual((first.statements, len(second.statements)), ([], 1), attribute)

    def test_a_second_failure_reaches_the_caller(self):
        """One retry only."""
        database = self.open(FakeConnection(failures=1), FakeConnection(failures=1))
        with self.assertRaises(Lost):
            database.execute("DELETE FROM t")

    def test_the_connection_has_a_timeout_and_keepalives(self):
        """The driver is faked, so no server is needed."""
        driver = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"psycopg": driver, "psycopg.rows": driver.rows}):
            db._connect_postgresql("postgresql://host/name")
            errors = db._connection_errors()
        options = driver.connect.call_args.kwargs
        names = ("connect_timeout", "keepalives", "keepalives_idle", "keepalives_interval", "keepalives_count")
        self.assertEqual([options[name] for name in names], [10, 1, 30, 10, 3])
        self.assertEqual(errors, (driver.OperationalError, driver.InterfaceError))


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
