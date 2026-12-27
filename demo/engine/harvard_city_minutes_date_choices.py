"""Preserve discrete planned road-closure options when two source clauses align."""
from datetime import date
import re

from harvard_city_minutes_boundaries import university_lines
from harvard_city_minutes_explicit_notices import NO_HEADINGS, contiguous_notes, sentences, with_explicit_notices
from harvard_city_minutes_linkage import DAY_NAME, WEEKDAYS
from harvard_city_minutes_modern import modern_rows
from harvard_city_minutes_trial import ROAD
from harvard_notices import CLOCK, at, clock


SLASH_DAY = rf"(?:{DAY_NAME})\s+\d{{1,2}}/\d{{1,2}}(?:/20\d{{2}})?"
DAY_FIELDS = re.compile(rf"^({DAY_NAME})\s+(\d{{1,2}})/(\d{{1,2}})(?:/(20\d{{2}}))?$", re.I)
NAMED_WAY = rf"(?-i:{ROAD.pattern})"
OPERATION_CHOICES = re.compile(
    rf"^(?P<address>\d+[A-Za-z]?\s+(?P<site_road>{NAMED_WAY}))\s*[-–—:]\s*"
    rf"(?:concrete\s+pour|crane\s+pick|paving)\s+(?:on\s+)?either\s+"
    rf"(?P<first>{SLASH_DAY})\s+or\s+(?P<second>{SLASH_DAY})\s*\.?$", re.I,
)
NEEDED_CLOSURE = re.compile(
    rf"^(?:a\s+)?(?:temporary\s+)?road\s+closure\s+(?:on\s+{NAMED_WAY})?"
    rf"(?P<hours>from\s+{CLOCK}\s*(?:to\s+|[–—-]\s*){CLOCK})\s+is\s+(?:needed|required)"
    rf"(?P<suffix>.*)$", re.I,
)
PUMP_POSITION = re.compile(rf"^\s*(?:,\s*)?and\s+a\s+pump\s+truck\s+will\s+be\s+on\s+site\s+near\s+"
                           rf"(?P<location>{NAMED_WAY})\s*\.?$", re.I)
DIRECT_ROAD = re.compile(rf"\broad\s+closure\s+on\s+({NAMED_WAY})", re.I)


def resolve_day(text, meeting):
    match = DAY_FIELDS.fullmatch(text)
    weekday, month, day, year = match.groups()
    choices = []
    for year_value in (int(year),) if year else (meeting.year, meeting.year + 1):
        try:
            result = date(year_value, int(month), int(day))
        except ValueError:
            continue
        if 0 <= (result - meeting).days <= 92 and result.weekday() == WEEKDAYS[weekday.casefold()]:
            choices.append(result)
    return choices[0] if len(choices) == 1 else None


def alternatives_claim(first, second, meeting):
    first_quote, first_lines = first
    second_quote, second_lines = second
    choices = OPERATION_CHOICES.fullmatch(first_quote)
    closure = NEEDED_CLOSURE.fullmatch(second_quote)
    if not choices or not closure:
        return None
    suffix = closure["suffix"].strip()
    pump = PUMP_POSITION.fullmatch(suffix)
    if suffix not in ("", ".") and not pump:
        return None
    days = [resolve_day(choices[name], meeting) for name in ("first", "second")]
    if not all(days) or days[0] >= days[1]:
        return None
    hours = closure.groups()[1:7]
    if not (1 <= int(hours[0]) <= 12 and 1 <= int(hours[3]) <= 12):
        return None
    try:
        start, end = clock(*hours[:3]), clock(*hours[3:])
    except ValueError:
        return None
    if end <= start:
        return None
    windows = []
    for day in days:
        begin, finish = at(day, start), at(day, end)
        if any(value.utcoffset() != value.replace(fold=1).utcoffset() for value in (begin, finish)):
            return None
        windows.append({"start": begin.isoformat(), "end": finish.isoformat()})
    road = DIRECT_ROAD.search(second_quote)
    return {"project": None, "record_origin": "institution_note", "action": "CLOSE", "scope": "road",
            "road": road[1].strip().rstrip(".") if road else None, "site_reference": choices["address"].strip(),
            "equipment_position": pump["location"].strip().rstrip(".") if pump else None,
            "modes": ["unknown"], "phase": "planned_alternatives", "time_kind": "alternative_local_windows",
            "schedule": {"kind": "mutually_exclusive", "windows": windows, "selection": None},
            "time_evidence": [choices["first"], choices["second"], closure["hours"]],
            "quote": first_quote + " " + second_quote,
            "lines": first_lines + [line for line in second_lines if line not in first_lines],
            "review_required": True, "activation": None, "clears_previous_restrictions": False}


def scan_alternatives(raw):
    prior = with_explicit_notices(raw, offline=False, unheaded=True)
    meeting = prior.get("meeting_date")
    notes = prior["advisories"]
    if not meeting and prior.get("error") == NO_HEADINGS:
        heading, printed = university_lines(raw)
        _, _, notes = modern_rows(printed)
        meeting = heading.isoformat()
    if not meeting:
        return prior
    extra = []
    day = date.fromisoformat(meeting)
    for block in contiguous_notes(notes):
        statements = list(sentences(block))
        for first, second in zip(statements, statements[1:]):
            if claim := alternatives_claim(first, second, day):
                extra.append(claim)
    if not extra:
        return prior
    return {**{key: value for key, value in prior.items() if key != "error"}, "meeting_date": meeting,
            "advisories": notes, "claims": [*prior["claims"], *extra]}
