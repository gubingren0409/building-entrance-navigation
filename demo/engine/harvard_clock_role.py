"""Offline compiler comparison that checks ownership of selected clocks."""
import re

from harvard_calendar_context import DATE_FIELDS, compile_with_calendar_context
from harvard_temporal_ownership import ACCESS_PREDICATE, SUPPORTED, clauses, enclosing, role


CLOCK_FIELDS = ("start_clock", "end_clock")
WORK_OWNER = re.compile(
    r"\b(?:work|construction|working|crew)\s+hours\s*:?"
    r"|\b(?:work|construction|crews?|contractors?)\s+"
    r"(?:(?:is|are|will|shall|normally|typically|scheduled\s+to|be|take\s+place)\s+)*"
    r"(?:will\s+)?(?:work|works|working|occur|occurs|run|runs|start|starts|begin|begins|end|ends|performed|conducted)\b",
    re.I,
)
WORK_HEADING = re.compile(r"\s*(?:typical\s+|daily\s+)?(?:work|construction|working|crew)\s+hours\s*:\s*", re.I)
ENTIRE = re.compile(r"\b(?:throughout|for the entire duration of)\b", re.I)
INTERMITTENT = re.compile(r"\b(?:intermittent\w*|periodic\w*|at times|as needed|may close)\b", re.I)


def work_owns_time(row, regions, lines):
    """Recognize an explicit work predicate or a pure neighboring work heading."""
    owner = enclosing(regions, row["line"], row["span"])
    if owner is None:
        return False
    left, _, body = owner
    prefix = body[:row["span"][0] - left]
    work = list(WORK_OWNER.finditer(prefix))
    if work:
        last = work[-1]
        if not ACCESS_PREDICATE.search(prefix[last.end():]):
            return True
    prior = lines.get(row["line"] - 1)
    if prior and WORK_HEADING.fullmatch(prior[1]):
        return not ACCESS_PREDICATE.search(prefix) and not re.search(r"[A-Za-z]", re.sub(
            r"\b(?:from|to|through|until|a\.?m\.?|p\.?m\.?)\b", "", prefix, flags=re.I))
    return False


def same_access_region(row, frame, base, regions, text):
    owner = enclosing(regions, frame["event_line"], base["anchors"]["event"])
    if owner is None or owner != enclosing(regions, row["line"], row["span"]):
        return False
    start, stop = base["anchors"]["event"]
    left, right = row["span"]
    gap = text[right:start] if right <= start else text[stop:left] if stop <= left else ""
    return not ACCESS_PREDICATE.search(gap)


def compile_clock_frame(item, lines, legacy, broad, supported, frame):
    """Withhold unowned clock evidence before rebuilding the time endpoints."""
    base, reason = compile_with_calendar_context(item, lines, legacy, broad, supported, frame, "supported")
    if base is None:
        return base, reason
    regions = clauses(lines)
    text = item["text"]
    decisions = {}
    chosen = dict(frame)
    for field in CLOCK_FIELDS:
        anchor = base["anchors"].get(field)
        if not anchor:
            continue
        row = supported[anchor["id"]]
        same_region = same_access_region(row, frame, base, regions, text)
        start = base["anchors"]["event"][0]
        prefix = text[start:row["span"][0]] if same_region else ""
        whole = ENTIRE.search(prefix) and not INTERMITTENT.search(prefix)
        if work_owns_time(row, regions, lines) and not whole:
            decisions[field] = "clock_belongs_to_work"
        elif role(row, frame, base, lines, supported, regions) not in SUPPORTED:
            decisions[field] = "clock_has_no_link_to_access_action"
        if field in decisions:
            chosen[field] = ""
    if not decisions:
        return base, None

    for field in DATE_FIELDS:
        if field.replace("_date", "_clock") not in decisions:
            continue
        anchor = base["anchors"].get(field)
        if not anchor:
            continue
        row = supported[anchor["id"]]
        if (work_owns_time(row, regions, lines) or not (
                same_access_region(row, frame, base, regions, text) or
                role(row, frame, base, lines, supported, regions) == "shared_date_heading")):
            decisions[field] = "date_has_no_independent_link_to_access_action"
            chosen[field] = ""
    if "start_clock" in decisions and chosen["end_clock"] and not chosen["end_date"]:
        chosen["end_clock"] = ""
        decisions["end_clock"] = "no_independent_end_day_after_clock_withheld"
    if frame["end_relation"] == "inclusive_day" and base["precision"] == "minute":
        chosen["end_relation"] = "unspecified"
    output, reason = compile_with_calendar_context(item, lines, legacy, broad, supported, chosen, "supported")
    if output is not None:
        output["clock_role"] = {key: {"id": frame[key], "reason": value} for key, value in decisions.items()}
        output["uncertainty"].append("clock_role_withheld_time_evidence")
    return output, reason
