"""The numbers the ops desk looks at, computed from the database."""

import datetime
import statistics

FINISHED_STATES = ("resolved", "closed", "opted_out")
RESCUED_OUTCOMES = ("reattempt", "address_update", "prepaid")
HUMAN_STATES = ("needs_human", "human")


def _moment(text):
    """Read a stored time. The TMS writes UTC as "Z", which older Pythons cannot read."""
    moment = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def _counts(rows, column):
    """Count the rows by the value of one column, leaving out empty values."""
    counts = {}
    for row in rows:
        if row[column]:
            counts[row[column]] = counts.get(row[column], 0) + 1
    return counts


def _median_minutes_to_resolve(rows):
    """Return the median minutes from creation to resolution, or None when nothing was resolved."""
    minutes = [(_moment(row["resolved_at"]) - _moment(row["created_at"])).total_seconds() / 60
               for row in rows if row["resolved_at"] is not None]
    if not minutes:
        return None
    return round(statistics.median(minutes), 1)


def _new_ndr_numbers(rows):
    """Count the deliveries that failed after we went live, and those we reached within 30 minutes."""
    live_since = min((_moment(row["created_at"]) for row in rows), default=None)
    new = [row for row in rows if row["attempted_at"] and _moment(row["attempted_at"]) >= live_since]
    quick = sum(1 for row in new
                if _moment(row["created_at"]) - _moment(row["attempted_at"]) <= datetime.timedelta(minutes=30))
    percent = round(100 * quick / len(new), 1) if new else None
    return {"new_ndrs": len(new), "contacted_in_30_min": quick, "contacted_in_30_min_percent": percent}


def _cost_numbers(database, where, values, rescued, usd_inr, message_fee_inr):
    """Return what the LLM calls and the messages cost, in total and per rescued shipment."""
    calls = database.one("SELECT COUNT(*) AS total, SUM(cost_usd) AS cost FROM llm_calls" + where, values)
    sent = database.one("SELECT COUNT(*) AS total FROM messages" + (where or " WHERE 1 = 1")
                        + " AND sender IN ('agent', 'human')", values)["total"]
    cost = calls["cost"] or 0.0
    channel_cost = round(sent * message_fee_inr, 2)
    per_rescued = round((cost * usd_inr + channel_cost) / rescued, 4) if rescued else None
    return {"llm_calls": calls["total"], "llm_cost_usd": round(cost, 6), "messages_sent": sent,
            "channel_cost_inr": channel_cost, "cost_inr_per_rescued": per_rescued}


def compute_metrics(database, usd_inr=90.0, tenant=None, message_fee_inr=0.0):
    """Count conversations by what happened to them, so the desk sees how many deliveries were saved."""
    own, where, values = "", "", ()
    if tenant is not None:
        own, values = " WHERE tenant = ?", (tenant,)
        where = " WHERE conversation_id IN (SELECT id FROM conversations WHERE tenant = ?)"
    rows = database.query(
        "SELECT state, outcome, created_at, resolved_at, attempted_at FROM conversations" + own, values)
    by_state, by_outcome = _counts(rows, "state"), _counts(rows, "outcome")
    contacted = database.one("SELECT COUNT(DISTINCT conversation_id) AS total FROM messages"
                             + (where or " WHERE 1 = 1") + " AND sender = 'agent'", values)["total"]
    rescued = sum(by_outcome.get(outcome, 0) for outcome in RESCUED_OUTCOMES)
    return {
        "conversations": len(rows),
        "contacted": contacted,
        "resolved": sum(by_state.get(state, 0) for state in FINISHED_STATES),
        "rescued": rescued,
        "rescued_percent": round(100 * rescued / contacted, 1) if contacted else 0.0,
        "needs_human": sum(by_state.get(state, 0) for state in HUMAN_STATES),
        "median_minutes_to_resolve": _median_minutes_to_resolve(rows),
        "by_outcome": by_outcome,
        "by_state": by_state,
        **_new_ndr_numbers(rows),
        **_cost_numbers(database, where, values, rescued, usd_inr, message_fee_inr),
    }
