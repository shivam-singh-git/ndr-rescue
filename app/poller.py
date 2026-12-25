"""Pull new NDRs from the TMS and start a conversation for each one that has none."""

import logging

from app.tms_client import TmsError

logger = logging.getLogger("poller")


def _start_page(agent, items, tms_api_key, max_new, brands, result):
    """Start conversations for the items of one page. Return False when the limit left items over.

    `brands` holds the pilot brands in folded case. When it is empty, every brand is taken.
    """
    for item in items:
        if result["started"] >= max_new:
            return False
        result["seen"] += 1
        if brands and isinstance(item, dict) and str(item.get("brand")).casefold() not in brands:
            result["other_brand"] += 1
            continue
        try:
            created = agent.start_with_ndr(item, tms_api_key)["created"]
        except Exception as error:  # one bad NDR must not block the ones after it
            result["skipped"] += 1
            ndr_id = item.get("ndr_id") if isinstance(item, dict) else None
            logger.warning("skipped NDR %s: %s", ndr_id, type(error).__name__)
            continue
        if created:
            result["started"] += 1
    return True


def _read_pages(agent, client, tms_api_key, cursor, max_new, max_pages, brands, result):
    """Read pages from the cursor on, until a limit is reached or the list ends."""
    pages_read = 0
    while pages_read < max_pages and result["started"] < max_new:
        path = "/v1/ndr?status=open&page=%d&per_page=50" % cursor["page"]
        # Low priority, so that live conversations keep their room under the rate limit.
        answer = client.request("GET", path, low_priority=True)
        pages_read += 1
        if not _start_page(agent, answer["data"], tms_api_key, max_new, brands, result):
            return  # The cursor stays, so the next call reads this page again.
        if answer["next_page"] is None:
            # Closed NDRs shift the pages. Sweeping again from the start catches what a shift hid.
            cursor["page"] = 1
            return
        cursor["page"] = answer["next_page"]


def poll_new_ndrs(agent, client, tms_api_key, cursor, max_new=20, max_pages=3, brands=()):
    """Start conversations for open NDRs and report what was done. `cursor` is kept by the caller."""
    result = {"seen": 0, "started": 0, "skipped": 0, "other_brand": 0}
    wanted = {brand.casefold() for brand in brands}
    try:
        _read_pages(agent, client, tms_api_key, cursor, max_new, max_pages, wanted, result)
    except TmsError as error:
        # The next scheduler call tries again. A network failure has neither a code nor a status.
        result["error"] = error.code or error.status or "TMS_UNAVAILABLE"
        logger.warning("poll ended early: %s", result["error"])
    result["page"] = cursor["page"]
    return result
