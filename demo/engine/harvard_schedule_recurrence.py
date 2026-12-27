"""Separate repeated access schedules from one-off reopening evidence."""
import re

from harvard_indexed_evidence import numbered_lines
from harvard_schedule_revision import candidate
from harvard_temporal_ownership import clauses


REPEAT = re.compile(
    r"\b(?:weekdays?|workdays?|weekends?|daily|nightly|M\s*[-–—]\s*F|"
    r"(?:Mondays?|Mon\.?)\s*(?:through|to|[-–—])\s*(?:Fridays?|Fri\.?)|"
    r"(?:Saturdays?|Sat\.?)\s*(?:and|through|to|[-–—])\s*(?:Sundays?|Sun\.?)|"
    r"(?:every|each)\s+(?:(?:business|work)\s+)?(?:day|morning|evening|night|weekday|weekend|workday)|"
    r"(?:every|each)\s+(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)|"
    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)s)\b", re.I,
)
BUSINESS_WINDOW = re.compile(r"\b(?:business hours|normal (?:working|work) hours|"
                             r"daylight hours|during (?:working|work) hours)\b", re.I)
END_OF_SHIFT = re.compile(r"\b(?:at|by)\s+(?:the\s+)?(?:end|close)\s+of\s+"
                          r"(?:the\s+|each\s+|every\s+)?(?:business day|workday|day|business|shift)\b", re.I)
LATER_BRANCH = re.compile(
    r"\b(?:however|whereas|but|while|and\s+(?:the|this|they|it)\s+[^.;]{0,45}"
    r"\b(?:will|may|can|must|is|are|has|have|was|were))\b", re.I,
)
EXPLICIT_REPORT = re.compile(r"\b(?:has|have|had)\s+(?:(?:already|since|now)\s+)?(?:been\s+)?re[- ]?opened\b", re.I)
NOW_MARKER = re.compile(r"\b(?:today|yesterday|last night|this morning|this afternoon)\b", re.I)


def policy_evidence(text, advisory, local_regions):
    if advisory["kind"] != "REOPEN":
        return None
    start, end = advisory["predicate_span"]
    for region_left, region_right, _ in local_regions:
        if region_left <= start < region_right:
            break
    else:
        return None
    left = max(region_left, advisory["site_span"][0])
    before, after = text[left:start], text[end:region_right]
    if branch := LATER_BRANCH.search(after):
        after = after[:branch.start()]
    if during := REPEAT.search(after):
        if len(after[:during.start()].split()) <= 12 and not NOW_MARKER.search(after[:during.start()]):
            return nonoperative(advisory, end + during.start(), end + during.end())
    if EXPLICIT_REPORT.search(text[start:end]) or NOW_MARKER.search(before + after):
        return None
    recurring = REPEAT.search(before) or BUSINESS_WINDOW.search(before)
    is_interval_end = re.search(r"\bthen\s*$", before, re.I) or END_OF_SHIFT.search(after)
    if recurring and is_interval_end:
        return nonoperative(advisory, left + recurring.start(), left + recurring.end())
    return None


def nonoperative(advisory, begin, end):
    return {**advisory, "kind": "RECURRING_ENDPOINT", "recurrence_span": [begin, end],
            "usable_as_live_update": False, "independent_open_status": "UNKNOWN"}


def split_advisories(text):
    """Preserve the frozen extractor, then partition its outputs by local recurrence evidence."""
    regions = [region for line in clauses(numbered_lines(text)).values() for region in line]
    revisions, standing = [], []
    for advisory in candidate(text):
        if recurrence := policy_evidence(text, advisory, regions):
            standing.append(recurrence)
        else:
            revisions.append(advisory)
    return revisions, standing
