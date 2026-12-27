"""Compare the public Harvard UDR bulletin with the reviewed Yard edition."""
from calendar import day_name
from datetime import date
import re

from harvard_notices import CLOCK, MONTHS, clock


YARD_SCHEDULE_ID = "E05"
YARD_SCHEDULE_URL = "https://accessibility.harvard.edu/campus-access"
DATE_WORDS = r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), ([A-Za-z]+) (\d{1,2})"
HEADING = re.compile(r"Winter Recess Yard Access \| " + DATE_WORDS + r"\s*[-–—]\s*" + DATE_WORDS, re.I)
SEASONAL = re.compile(
    r"Beginning at " + CLOCK + r" on " + DATE_WORDS
    + r", entry to Harvard Yard will be limited to (\w+) gates due to reduced activity during Winter Recess\. "
    + r"([A-Za-z ,()]+?) gates will remain open 24 hours a day\. "
    + r"Standard gate operations will resume at " + CLOCK + r" on " + DATE_WORDS + r"\.",
    re.I,
)
GATE_COUNTS = {name: i for i, name in enumerate(
    ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"), start=1)}
GATE_SECTION = "Harvard Yard Gate Information"
AFTER_GATE_SECTION = "Harvard University Disability Resources"
REFERENCE_LINES = frozenset({
    "The location of the above gates can be found on Harvard University Planning and Design's Gated History webpage.",
    "Gate openings are subject to change. While UDR will make efforts to keep this webpage information current, "
    "there may be brief inaccuracies to account for website updates when gate closures change.",
})


def endpoint(hour, minute, meridiem, weekday, month, day):
    if not 1 <= int(hour) <= 12 or int(minute or 0) >= 60:
        raise ValueError("Invalid publisher clock")
    day_value = date(2000, MONTHS[month.casefold()], int(day))
    value = clock(hour, minute, meridiem)
    return f"{day_value:%m-%d} {value:%H:%M} {weekday.casefold()}"


def parse_yard_gate_window(plain):
    """Keep the publisher's month/day and weekday without borrowing a year."""
    lines = plain.splitlines()
    if lines.count(GATE_SECTION) != 1:
        return None
    start = lines.index(GATE_SECTION) + 1
    try:
        end = lines.index(AFTER_GATE_SECTION, start)
        heading, paragraph, *notes = lines[start:end]
        head = HEADING.fullmatch(heading)
        match = SEASONAL.fullmatch(paragraph)
        if not head or not match or any(note not in REFERENCE_LINES for note in notes):
            return None
        paragraph_dates = (*match.groups()[3:6], *match.groups()[11:14])
        if tuple(word.casefold() for word in paragraph_dates) != tuple(word.casefold() for word in head.groups()):
            return None
        count = GATE_COUNTS.get(match[7].casefold(), 0)
        gates = sorted(name.casefold() for name in re.split(r",\s*(?:and\s+)?|\s+and\s+", match[8]))
        if count != len(gates) or len(set(gates)) != count:
            return None
        return {"start": endpoint(*match.groups()[:6]), "end": endpoint(*match.groups()[8:]), "gates": gates}
    except (KeyError, ValueError):
        return None


def reviewed_endpoint(moment):
    return f"{moment:%m-%d %H:%M} {day_name[moment.weekday()].casefold()}"


def valid_yard_gate_window(value):
    if value is None:
        return True
    if not isinstance(value, dict) or set(value) != {"start", "end", "gates"}:
        return False
    return (all(isinstance(value[key], str) and re.fullmatch(
                r"\d{2}-\d{2} \d{2}:\d{2} [a-z]+", value[key]) for key in ("start", "end"))
            and isinstance(value["gates"], list) and 1 <= len(value["gates"]) <= 9
            and all(isinstance(gate, str) and re.fullmatch(r"[a-z ()]+", gate) for gate in value["gates"])
            and sorted(set(value["gates"])) == value["gates"])


def yard_gate_evidence(policy, known, latest, now, fresh_after):
    """Keep a newly read disagreement until a publisher match or policy review."""
    check = {"source": YARD_SCHEDULE_URL, "status": "REVIEWED_SCHEDULE_ONLY"}
    if latest and latest["checked_at"] <= now:
        check.update(checked_at=latest["checked_at"].isoformat(), fetch_status=latest["status"])
    if (not known or "yard_gate_window" not in known or known["checked_at"] > now
            or known["checked_at"].astimezone(policy.start.tzinfo).date() < policy.observed):
        return check
    expected = {"start": reviewed_endpoint(policy.start), "end": reviewed_endpoint(policy.end),
                "gates": sorted(name.casefold() for name in policy.data["permitted_entry_gates"])}
    statement = known["yard_gate_window"]
    check.update(observed_at=known["checked_at"].isoformat(), published_window=statement, sha256=known["hash"])
    if statement != expected:
        check["status"] = "REVIEW_REQUIRED"
    elif (latest and latest["status"] == "FETCHED" and latest["checked_at"] == known["checked_at"]
          and known["checked_at"].timestamp() > fresh_after):
        check["status"] = "PUBLISHED_GATES_MATCH"
    return check
