"""A separate, read-only channel for unverified public notice interpretations."""
from datetime import date, datetime
import logging
import re

from harvard_advisory_calendar import scheduled
from harvard_notices import NY

LOG = logging.getLogger(__name__)
SCOPES = {"road_segment", "sidewalk", "crosswalk", "library_locations", "library_service_room",
          "parking", "bridge", "path", "bike_lane", "building", "door", "service", "gate", "yard_entry"}
ACTIONS = {"CLOSE", "REOPEN", "LIMIT_ENTRY", "RECOMMEND_DETOUR", "NOT_AFFECTED", "EVACUATE"}


def analyze(text, url, published=None, *, preview=False):
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ValueError("Invalid notice length")
    if published:
        published = date.fromisoformat(published).isoformat()
    rows = scheduled({"text": text, "url": url, "published_on": published})
    items = []
    for row in rows:
        if row["scope"] not in SCOPES or row["action"] not in ACTIONS:
            continue
        # Existing operational alerts are already shown on the route. Only the
        # supplemental extractor supplies a literal evidence field.
        if not preview and not row.get("evidence"):
            continue
        evidence = row.get("evidence") or text[row["evidence_start"]:row["evidence_end"]]
        if not evidence or evidence not in text:
            continue
        mode = row.get("mode") or []
        if isinstance(mode, str):
            mode = [mode]
        items.append(dict(target=row["target"], action=row["action"], scope=row["scope"],
                          mode=mode, start=row.get("start"), end=row.get("end"),
                          excerpt=evidence[:360], review_required=True,
                          usable_as_live_update=False))
    return items


def preview_notice(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid input")
    return analyze(data.get("text"), "https://example.invalid/preview",
                   data.get("published"), preview=True)


def supplementary(text, url, published=None):
    # The optional analysis can never turn a successful official refresh into a failure.
    if not isinstance(text, str) or not text or len(text) > 12000:
        return []
    if not re.search(r"closed?|closure|re-?open|remain accessible|detour", text, re.I):
        return []
    try:
        return analyze(text, url, published)
    except (TypeError, ValueError, LookupError, ArithmeticError):
        LOG.warning("Skipped unsupported advisory text from %s", url, exc_info=True)
        return []


def published_items(rows, now):
    items, seen = [], set()
    for source in rows:
        for item in source.get("supplementary", ()):
            if item.get("usable_as_live_update") is not False:
                continue
            key = tuple(item[k] for k in ("target", "scope", "action", "start", "end"))
            if key in seen:
                continue
            if item["end"] and datetime.fromisoformat(item["end"]).replace(tzinfo=NY) <= now:
                continue
            if item["start"] and item["start"][:10] < now.date().isoformat() and not item["end"]:
                continue
            seen.add(key)
            items.append(dict(item, url=source["url"], operator_copy=source["status"]=="OPERATOR_COPY"))
    return items
