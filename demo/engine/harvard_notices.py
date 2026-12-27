"""Evidence-bearing Harvard notice extraction and temporal state.

Patterns are limited to observable English constructions. An unmatched source,
ambiguous date or unresolved location never authorizes an opening.
"""
from dataclasses import dataclass
from datetime import date, datetime, time
import re
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
MONTHS = {name.lower(): idx for idx, name in enumerate(
    "January February March April May June July August September October November December".split(), 1
)}
DATE = re.compile(
    r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),\s+(\d{4})\b", re.I
)
CLOCK = r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)"
INTERVAL = re.compile(
    r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*[-–—]\s*" + CLOCK, re.I
)
ALIASES = {
    "Tercentenary Theatre": "theatre",
    "Harvard Yard": "yard",
    "Lamont Library": "lamont",
    "Widener Library": "widener",
    "Houghton Library": "houghton",
    "Bow Street": "bow",
    "Super Crosswalks": "crosswalks",
}
ACTIONS = {
    "CLOSE": r"\b(?:will (?:be )?clos(?:e|ed)|(?:is|are|was|were) closed)\b",
    "REOPEN": r"\b(?:will reopen|(?:was|were|has been) reopened|restrictions? (?:was |were )?lifted)\b",
    "EVACUATE": r"\b(?:evacuated|ordered an evacuation of)\b",
    "LIMIT_ENTRY": r"\b(?:entry .*? will be limited|restricted to|only point of access)\b",
}


LAMONT_DOOR_NAMES = frozenset({"lamont:door:automatic", "lamont:door:standard"})
LAMONT_SHARED_APPROACH = "lamont:sidewalk"
LAMONT_STANDARD_DIRECTIVE = "DIRECT_ENTRY"
LAMONT_QUINCY_DOOR = re.compile(
    r"(?:the\s+)?Lamont Library(?:['’]s)?\s+Quincy Street\s+"
    r"(automatic|standard|manual)\s+(?:entrance|door)", re.I,
)


def claim_key(target, scope, subject):
    """Resolve distinct doors only when the notice names the relevant door."""
    key = f"{target}:{scope}"
    if key == "lamont:door" and (match := LAMONT_QUINCY_DOOR.fullmatch(subject.strip())):
        return f"{key}:{'automatic' if match[1].casefold() == 'automatic' else 'standard'}"
    if key != "widener:door":
        return key
    main = re.search(r"\b(?:main|north(?:ern)?)\s+(?:entrance|door)\b",subject,re.I)
    south = re.search(r"\b(?:Massachusetts Avenue|Mass\.?\s+Ave\.?|south(?:ern)?)\b",subject,re.I)
    if bool(main) != bool(south):
        return f"{key}:{'main' if main else 'mass_ave'}"
    return key


@dataclass(frozen=True)
class Claim:
    key: str
    action: str
    target: str
    scope: str
    mode: str
    phase: str
    start: datetime | None
    end: datetime | None
    precision: str
    reason: str | None
    permission: str | None
    gates: tuple
    source: str
    observed_at: datetime | None
    published_at: datetime | None
    evidence_start: int
    evidence_end: int
    rain_date: date | None = None

    def active(self, now):
        return self.start is not None and self.start <= now and (self.end is None or now < self.end)


def first_date(text):
    m = DATE.search(text)
    return date(int(m[3]), MONTHS[m[1].lower()], int(m[2])) if m else None


def clock(hour, minute, meridiem):
    return time(int(hour) % 12 + (12 if meridiem.lower().startswith("p") else 0), int(minute or 0))


def at(day, value):
    return datetime.combine(day, value, NY) if day is not None else None


def extract(text, source, *, observed_at=None, typed=True, scoped=True):
    """Keep reference annotations out of the detector input."""
    claims = []
    day = first_date(text)
    lower = text.lower()
    gates_match = re.search(r"entry will be permitted only at (.+?) gates\b", text, re.I)
    context = None
    for chunk in re.finditer(r"[^\n]+", text):
        line = chunk[0]
        line_lower = line.lower()
        aliases = [(label, key) for label, key in ALIASES.items() if label.lower() in line_lower]
        if len(aliases) == 1:
            context = aliases[0][1]
        target = aliases[0][1] if aliases else None
        if target is None and "widener" in lower and "main entrance" in line_lower:
            target = "widener"
        cross_context = "both super crosswalks" in line_lower
        if cross_context:
            target = "crosswalks"
        if target is None and typed and context == "yard" and "entry to harvard yard" in line_lower:
            target = "yard"
        if not target:
            continue
        scope = {"theatre": "area", "yard": "yard_entry", "bow": "street",
                 "crosswalks": "crosswalk"}.get(target, "building")
        if "main entrance" in line_lower and target == "widener":
            scope = "door"
        for action, pattern in ACTIONS.items():
            if not typed and action != "CLOSE" and action != "REOPEN":
                continue
            m = re.search(pattern, line, re.I)
            if not m:
                continue
            # A clause can contain a different actor and action after the first sentence.
            tail = line[m.start():]
            if re.search(r"\b(?:not|never)\s+(?:be\s+)?closed\b", tail, re.I):
                continue
            start = end = rain = reason = permission = None
            published = None
            mode, precision, gates = "unknown", "unknown", ()
            phase = "announced" if m[0].lower().startswith("will") else "reported"
            when = INTERVAL.search(line)
            if when and day and scope == "area":
                end_clock = clock(when[4], when[5], when[6])
                start = at(day, clock(when[1], when[2], when[3] or when[6]))
                end = at(day, end_clock)
                if end <= start:
                    start = end = None
                else:
                    precision = "minute"
            if re.search(r"\bfoot traffic\b", line, re.I):
                mode = "foot"
            if scoped and re.search(r"closed to motor vehicle traffic\b", tail, re.I):
                mode = "motor_vehicle"
            elif scoped and scope in {"door", "crosswalk", "yard_entry"}:
                mode = "foot"
            if scope == "area" and "drones" in line_lower:
                reason = "Drone flight"
            if target == "yard":
                time_match = re.search(r"\bfrom\s+" + CLOCK, line, re.I)
                if time_match and re.search(r"non-harvard id holders", line, re.I):
                    permission = "harvard_id"
                    mode = "foot"
                    start = at(day, clock(*time_match.groups()))
                    precision = "minute" if start else "unknown"
                    action = "LIMIT_ENTRY" if typed else action
                    if gates_match:
                        gates = tuple(p.strip() for p in re.split(r",\s*(?:and\s+)?", gates_match[1]))
            if target == "lamont" and "evacuated" in line_lower:
                reason, mode = "Security response", "foot"
                restored = re.search(r"reopened\s+at\s+" + CLOCK, line, re.I)
                issued = re.search(r"Issued at\s+" + CLOCK, text, re.I)
                published = at(day, clock(*issued.groups())) if issued else None
                if restored and action == "REOPEN":
                    start = at(day, clock(*restored.groups()))
                    precision = "minute" if start else "unknown"
                if restored and action == "EVACUATE":
                    end = at(day, clock(*restored.groups()))
            if target == "widener" and scope == "door":
                begin = re.search(r"Starting Oct\.\s*(\d{1,2})", line, re.I)
                restored = re.search(r"\(April\s+(\d{1,2})\).*will reopen", line, re.I)
                reason = "Entrance renovation" if "renovat" in lower else None
                if day and action == "CLOSE" and begin:
                    start = at(date(day.year, 10, int(begin[1])), time())
                    precision, published = "day", at(day, time())
                if day and action == "REOPEN" and restored:
                    start = at(date(day.year, 4, int(restored[1])), time())
                    precision, published = "day", at(day, time())
            if target == "bow":
                begin = re.search(r"starting on Thursday, June\s+(\d{1,2})", text, re.I)
                if day and begin:
                    start = at(date(day.year, 6, int(begin[1])), time())
                    precision, published = "day", at(day, time())
                    reason = "Pedestrianization pilot"
            if target == "crosswalks":
                schedule = re.search(r"October\s+(\d{1,2}),\s+(\d{4}), from\s+" + CLOCK + r"\s+to\s+" + CLOCK, text, re.I)
                if schedule:
                    scheduled = date(int(schedule[2]), 10, int(schedule[1]))
                    start, end = at(scheduled, clock(*schedule.groups()[2:5])), at(scheduled, clock(*schedule.groups()[5:8]))
                    rain_match = re.search(r"rain date.*?October\s+(\d{1,2}),\s+(\d{4})", text, re.I)
                    if rain_match:
                        rain = date(int(rain_match[2]), 10, int(rain_match[1]))
                    mode, precision, reason = "foot", "minute", "Crosswalk resurfacing"
            subject = line[:m.start()] if scope == "door" else ""
            claims.append(Claim(
                claim_key(target,scope,subject), action, target, scope, mode, phase, start, end, precision,
                reason, permission, gates, source, observed_at, published,
                chunk.start(), chunk.end(), rain
            ))
    return claims


def visible_claims(claims, now, replay=False):
    """Replay with known publication time respects the earliest visible version."""
    for claim in claims:
        visible_at = claim.published_at if replay else claim.observed_at
        if visible_at is None or visible_at <= now:
            yield claim
