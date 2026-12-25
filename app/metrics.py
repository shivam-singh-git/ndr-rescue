"""The numbers the ops desk looks at, computed from the database."""

import datetime
import statistics

FINISHED_STATES = ("resolved", "closed", "opted_out")
RESCUED_OUTCOMES = ("reattempt", "address_update", "prepaid")
HUMAN_STATES = ("needs_human", "human")


def _total(database, sql):
    """Return the single number of a counting query."""
    return database.one(sql)["total"]


def _counts(database, sql):
    """Turn rows of (name, total) into a dict."""
    return {row["name"]: row["total"] for row in database.query(sql)}


def _median_minutes_to_resolve(database):
    """Return the median minutes from creation to resolution, or None when nothing was resolved."""
    rows = database.query("SELECT created_at, resolved_at FROM conversations WHERE resolved_at IS NOT NULL")
    minutes = []
    for row in rows:
        created = datetime.datetime.fromisoformat(row["created_at"])
        resolved = datetime.datetime.fromisoformat(row["resolved_at"])
        minutes.append((resolved - created).total_seconds() / 60)
    if not minutes:
        return None
    return round(statistics.median(minutes), 1)


def _llm_numbers(database, rescued, usd_inr):
    """Return the number and cost of the LLM calls, and the cost in rupees of one rescued shipment."""
    row = database.one("SELECT COUNT(*) AS total, SUM(cost_usd) AS cost FROM llm_calls")
    cost = row["cost"] or 0.0
    per_rescued = None
    if rescued:
        per_rescued = round(cost * usd_inr / rescued, 4)
    return {"llm_calls": row["total"], "llm_cost_usd": round(cost, 6), "cost_inr_per_rescued": per_rescued}


def compute_metrics(database, usd_inr=90.0):
    """Count conversations by what happened to them, so the desk sees how many deliveries were saved."""
    by_state = _counts(database, "SELECT state AS name, COUNT(*) AS total FROM conversations GROUP BY state")
    by_outcome = _counts(
        database,
        "SELECT outcome AS name, COUNT(*) AS total FROM conversations "
        "WHERE outcome IS NOT NULL AND outcome <> '' GROUP BY outcome")
    contacted = _total(database, "SELECT COUNT(DISTINCT conversation_id) AS total FROM messages WHERE sender = 'agent'")
    rescued = sum(by_outcome.get(outcome, 0) for outcome in RESCUED_OUTCOMES)
    rescued_percent = 0.0
    if contacted:
        rescued_percent = round(100 * rescued / contacted, 1)
    return {
        "conversations": _total(database, "SELECT COUNT(*) AS total FROM conversations"),
        "contacted": contacted,
        "resolved": sum(by_state.get(state, 0) for state in FINISHED_STATES),
        "rescued": rescued,
        "rescued_percent": rescued_percent,
        "needs_human": sum(by_state.get(state, 0) for state in HUMAN_STATES),
        "median_minutes_to_resolve": _median_minutes_to_resolve(database),
        "by_outcome": by_outcome,
        "by_state": by_state,
        **_llm_numbers(database, rescued, usd_inr),
    }
