"""Development-only evidence for explicit mode lists on a reopening predicate."""
import re

from harvard_indexed_evidence import numbered_lines
from harvard_temporal_ownership import clauses


LEAD = re.compile(r"^\s+to\s+(?:both\s+)?", re.I)
SEPARATOR = re.compile(r"\s*(?:,\s*(?:and\s+)?|\s+and\s+)", re.I)
MODE_LIST_MEMBER = re.compile(
    r"(?P<foot>pedestrians?|foot traffic|people walking|walkers?)\b"
    r"|(?P<bicycle>cyclists?|bicyclists?|bicycles?|people cycling)\b"
    r"|(?P<motor_vehicle>motor vehicle traffic|vehicular traffic|motor vehicles?|motorists?|cars?)\b",
    re.I,
)
CONDITIONED_MEMBER = re.compile(r"^\s+(?:only|who\b|with\b|walking (?:their|the)\b)", re.I)


def explicit_modes(text, reopening):
    """Read grammatical list members immediately after the existing predicate."""
    if reopening["kind"] != "REOPEN":
        return reopening
    begin = reopening["predicate_span"][1]
    preceding = reopening["predicate_span"][0]
    ends = [right for regions in clauses(numbered_lines(text)).values() for left, right, _ in regions
            if left <= preceding < right]
    if len(ends) != 1:
        return reopening
    tail = text[begin:ends[0]]
    lead = LEAD.match(tail)
    if lead is None:
        return reopening
    cursor = lead.end()
    members = {}
    while match := MODE_LIST_MEMBER.match(tail, cursor):
        if CONDITIONED_MEMBER.match(tail[match.end():]):
            return reopening
        members[match.lastgroup] = [begin + match.start(), begin + match.end()]
        separator = SEPARATOR.match(tail, match.end())
        if separator is None:
            break
        cursor = separator.end()
    if len(members) < 2:
        return reopening
    return {**reopening, "mode": "mixed" if "foot" in members else "motor_vehicle_and_bicycle",
            "explicit_mode_spans": members, "usable_as_live_update": False}
