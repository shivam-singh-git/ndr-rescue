"""Tests of the metrics against rows written by hand."""

import unittest

from app import db
from app.metrics import compute_metrics


class MetricsTest(unittest.TestCase):
    """Every number of the desk."""

    def setUp(self):
        """Start with empty tables."""
        self.database = db.Database("sqlite:///:memory:")
        self.database.create_schema()
        self.count = 0

    def add(self, state, outcome=None, resolved_minute=None, contacted=True):
        """Insert one conversation created at 10:00, with one agent message when contacted."""
        self.count += 1
        resolved_at = None
        if resolved_minute is not None:
            resolved_at = "2026-12-25T10:%02d:00.000000+00:00" % resolved_minute
        conversation_id = "c%d" % self.count
        db.insert(self.database, "conversations", {
            "id": conversation_id, "tenant": "t", "ndr_id": conversation_id, "state": state, "outcome": outcome,
            "created_at": "2026-12-25T10:00:00.000000+00:00", "resolved_at": resolved_at})
        if contacted:
            for text in ("first", "second"):
                db.append_numbered(self.database, "messages", conversation_id, {"sender": "agent", "text": text})

    def test_empty_database(self):
        """No division by zero and no median."""
        metrics = compute_metrics(self.database)
        self.assertEqual(metrics["conversations"], 0)
        self.assertEqual(metrics["rescued_percent"], 0.0)
        self.assertIsNone(metrics["median_minutes_to_resolve"])
        self.assertEqual(metrics["by_outcome"], {})
        self.assertEqual(metrics["by_state"], {})

    def test_counts(self):
        """One of each kind."""
        self.add("resolved", "reattempt", 10)
        self.add("resolved", "address_update", 20)
        self.add("resolved", "rto", 45)
        self.add("closed", "closed_abuse")
        self.add("opted_out", contacted=False)
        self.add("needs_human", "handed_to_ops")
        self.add("human")
        metrics = compute_metrics(self.database)
        self.assertEqual(metrics["conversations"], 7)
        self.assertEqual(metrics["contacted"], 6)
        self.assertEqual(metrics["resolved"], 5)
        self.assertEqual(metrics["rescued"], 2)
        self.assertEqual(metrics["rescued_percent"], 33.3)
        self.assertEqual(metrics["needs_human"], 2)
        self.assertEqual(metrics["median_minutes_to_resolve"], 20.0)
        self.assertEqual(metrics["by_state"]["resolved"], 3)
        self.assertNotIn(None, metrics["by_outcome"])

    def test_median_of_an_even_count(self):
        """The middle of the two middle values."""
        self.add("resolved", "prepaid", 10)
        self.add("resolved", "prepaid", 15)
        metrics = compute_metrics(self.database)
        self.assertEqual(metrics["median_minutes_to_resolve"], 12.5)
        self.assertEqual(metrics["rescued_percent"], 100.0)


if __name__ == "__main__":
    unittest.main()
