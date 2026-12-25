"""Tests of the calendar rules."""

import datetime
import unittest

from app import dates

FRIDAY = datetime.date(2026, 12, 25)


def december(day):
    """Return a date in December 2026."""
    return datetime.date(2026, 12, day)


def utc(hour, minute=0):
    """Return a UTC moment on the test Friday."""
    return datetime.datetime(2026, 12, 25, hour, minute, tzinfo=datetime.timezone.utc)


class DatesTest(unittest.TestCase):
    """The window, the Sunday rule and the slot cut-offs."""

    def test_window_and_sunday(self):
        """Only today to three days ahead, never a Sunday."""
        allowed = [day for day in range(23, 31) if dates.is_allowed(december(day), FRIDAY)]
        self.assertEqual(allowed, [25, 26, 28])

    def test_nearest_allowed(self):
        """The examples of the specification."""
        for asked, expected in ((27, 28), (30, 28), (24, 25), (26, 26)):
            self.assertEqual(dates.nearest_allowed(december(asked), FRIDAY), december(expected))

    def test_india_date(self):
        """Late evening in UTC is already the next day in India."""
        self.assertEqual(dates.india_date(utc(20)), december(26))

    def test_slot_cutoffs(self):
        """A slot closes at its hour in IST."""
        self.assertTrue(dates.slot_still_possible("morning", utc(5, 29)))
        self.assertFalse(dates.slot_still_possible("morning", utc(5, 30)))
        self.assertFalse(dates.slot_still_possible("afternoon", utc(9, 30)))
        self.assertTrue(dates.slot_still_possible("evening", utc(13, 29)))
        self.assertFalse(dates.slot_still_possible("evening", utc(13, 30)))
