"""Extract explicit physical deactivations and unheaded road notices for review."""
from datetime import date
import re

from harvard_city_minutes_boundaries import university_lines
from harvard_city_minutes_linkage import DAY, calendar_day, dated_days
from harvard_city_minutes_modern import modern_rows, scan
from harvard_city_minutes_trial import CLAUSE, CYCLISTS, DRIVERS, ROAD, WALKERS


OFFLINE_FACILITY = r"(?P<facility>(?:north\s+|south\s+|east\s+|west\s+)?(?:sidewalks?|walkways?|footpaths?|crosswalks?))"
FRONTAGE = r"(?:in\s+front\s+of|along|on|at)"
FACILITY_LOCATION = rf"(?:\d+[a-z]?\s+)?(?-i:{ROAD.pattern})|(?:the\s+)?(?:construction|work|project)\s+site"
OFFLINE = re.compile(
    rf"^(?:(?P<start>(?:starting|beginning)\s+{DAY.pattern}),\s*)?"
    rf"(?:the\s+)?{OFFLINE_FACILITY}(?:\s+and\s+(?P<also>parking\s+(?:spots?|spaces?)))?"
    rf"(?:\s+(?P<where>{FRONTAGE}\s+(?:{FACILITY_LOCATION})))?\s+"
    r"(?P<verb>will\s+be|is|are)\s+(?:taken\s+)?off[ -]?line\b", re.I,
)
ROAD_CLOSURE_ON = re.compile(r"\b(?:will\s+require\s+(?:a\s+)?|there\s+will\s+be\s+(?:a\s+)?)"
                             r"road\s+closure\s+on\s+", re.I)
STATED_ROAD_CLOSURE = re.compile(r"^(?:a\s+|the\s+)?road\s+closure\s+on\s+", re.I)
CONFIRMED = re.compile(r"^(?:will\s+be\s+(?:required|in\s+effect)|is\s+scheduled|will\s+take\s+place)\b", re.I)
POSITION_REQUIRES_CLOSURE = re.compile(r"\b(?:crane|lift|hoist|equipment)\s+will\s+be\s+"
                                        r"(?:positioned|placed|set\s+up)\s+on\s+", re.I)
REQUIRES_ROAD_CLOSURE = re.compile(r"^(?:which\s+will\s+require\s+(?:a\s+)?|"
                                   r"and\s+will\s+require\s+(?:a\s+)?)road\s+closure\b", re.I)
WILL_CLOSE = re.compile(r"^(?:will\s+be|is\s+currently|is)\s+closed\b", re.I)
UNCERTAIN_SCOPE = re.compile(r"\b(?:no\s+(?:road|street)\s+closures?|rescind\w*|cancel\w*|"
                             r"no\s+longer\s+required|will\s+not\s+(?:be\s+closed|require)|reopen\w*|"
                             r"permit\s+(?:application|request)|applied\s+for\s+a\s+permit)\b", re.I)
CONDITION = re.compile(r"\b(?:may|might|unless|if|except|proposed|potential|request(?:s|ed)?|subject\s+to)\b", re.I)
PHYSICAL_SENTENCE = re.compile(r"\S.*?(?:[.!?](?=\s+[A-Z]|$)|$)")
CONTINUITY_CONFLICT = re.compile(
    r"\b(?:but|although|however|yet|while)\s+(?:(?:it|they|the\s+(?:sidewalks?|walkways?|footpaths?|crosswalks?))\s+)?"
    r"(?:(?:will|would|shall)\s+)?(?:remain|stay)\s+(?:open|accessible)\b", re.I,
)
MONTH_END = re.compile(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)$", re.I)
DAY_CONTINUATION = re.compile(r"^\d{1,2}(?:st|nd|rd|th)?\b", re.I)
BETWEEN = re.compile(r"^from\s+", re.I)
MODE_TO = re.compile(r"^(?:to|for)\s+([^,.;!?]+)", re.I)
NO_HEADINGS = "No verified Harvard project headings or explicit no-work advisory"


def sentences(lines, pattern=CLAUSE):
    chunks, text = [], ""
    for line in lines:
        start = len(text)
        text += line["text"] + " "
        chunks.append((start, len(text) - 1, line))
    for clause in pattern.finditer(text.rstrip()):
        evidence = [line for start, end, line in chunks if start < clause.end() and end > clause.start()]
        yield clause[0].strip(), evidence


def offline_claim(quote, evidence, project, meeting):
    match = OFFLINE.match(quote)
    if not match or CONTINUITY_CONFLICT.search(quote[match.end():]):
        return None
    road = ROAD.search(match["where"] or "")
    planned = match["verb"].casefold() == "will be"
    claim = {"project": project, "record_origin": "named_project", "action": "CLOSE",
             "scope": "crosswalk" if match["facility"].casefold().endswith(("crosswalk", "crosswalks")) else "sidewalk",
             "modes": ["foot"], "road": road[0].strip().rstrip(".") if road else None,
             "phase": "conditional" if CONDITION.search(quote) else "planned" if planned else "reported",
             "time_kind": "unknown", "quote": quote, "lines": evidence, "location_qualifier": match["where"],
             "coaffected_facilities": [match["also"]] if match["also"] else [],
             "review_required": True, "activation": None, "clears_previous_restrictions": False}
    if match["start"] and (start := calendar_day(match, meeting)):
        claim.update(time_kind="planned_start_only", time_evidence=match["start"],
                     schedule={"kind": "start_day", "start_day": start.isoformat(), "end_day": None, "hours": None})
    return claim


def contiguous_notes(advisories):
    batch = []
    for note in advisories:
        if note["kind"] != "unassigned_institution_note":
            if batch:
                yield batch
                batch = []
            continue
        if batch:
            last = batch[-1]
            distance = note["bounds"][1] - last["bounds"][1]
            same_column = abs(note["bounds"][0] - last["bounds"][0]) <= 6
            lowercase = note["text"][:1].islower()
            split_day = MONTH_END.search(last["text"]) and DAY_CONTINUATION.match(note["text"])
            if (note["page"] != last["page"] or not 0 < distance <= 21 or not same_column
                    or last["text"].endswith((".", "!", "?")) or not (lowercase or split_day)):
                yield batch
                batch = []
        batch.append(note)
    if batch:
        yield batch


def unheaded_claim(quote, evidence, meeting):
    if UNCERTAIN_SCOPE.search(quote):
        return None
    phase = "planned"
    if closure := ROAD_CLOSURE_ON.search(quote):
        road = ROAD.match(quote, closure.end())
        if not road:
            return None
        tail = quote[road.end():].strip()
    elif position := POSITION_REQUIRES_CLOSURE.search(quote):
        road = ROAD.match(quote, position.end())
        if not road or not (access := REQUIRES_ROAD_CLOSURE.match(quote[road.end():])):
            return None
        tail = quote[road.end() + access.end():].strip()
    elif stated := STATED_ROAD_CLOSURE.match(quote):
        road = ROAD.match(quote, stated.end())
        if not road or not (access := CONFIRMED.match(quote[road.end():])):
            return None
        tail = quote[road.end() + access.end():].strip()
    else:
        road = ROAD.match(quote)
        if not road or not (access := WILL_CLOSE.match(quote[road.end():])):
            return None
        phase = "planned" if access[0].casefold().startswith("will") else "reported"
        tail = quote[road.end() + access.end():].strip()
    modes = []
    if mode_text := MODE_TO.match(tail):
        governed = re.split(r"\b(?:from|starting|beginning|until|on|except|with)\b", mode_text[1], maxsplit=1)[0]
        modes = sorted(kind for kind, words in (("foot", WALKERS), ("motor_vehicle", DRIVERS), ("bicycle", CYCLISTS))
                       if words.search(governed))
    extent = None
    if (loc := BETWEEN.match(tail)) and (origin := ROAD.match(tail, loc.end())):
        if (to := re.match(r"to\s+", tail[origin.end():], re.I)) and (end := ROAD.match(tail, origin.end() + to.end())):
            extent, tail = tail[:end.end()].strip(), tail[end.end():].strip()
    claim = {"project": None, "record_origin": "institution_note", "action": "CLOSE", "scope": "road",
             "modes": modes or ["unknown"], "road": road[0].strip().rstrip("."),
             "phase": "conditional" if CONDITION.search(quote) else phase, "time_kind": "unknown",
             "location_qualifier": extent, "quote": quote, "lines": evidence,
             "review_required": True, "activation": None, "clears_previous_restrictions": False}
    if schedule := dated_days(tail, meeting):
        claim.update(time_kind=schedule["kind"], time_evidence=schedule["quote"], schedule=schedule)
    return claim


def with_explicit_notices(raw, *, offline, unheaded):
    """Keep the deployed scan unchanged unless bounded evidence adds a review candidate."""
    baseline = scan(raw, modern=True)
    meeting = baseline.get("meeting_date")
    advisories = baseline["advisories"]
    if not meeting and unheaded and baseline.get("error") == NO_HEADINGS:
        fallback_date, printed = university_lines(raw)
        _, _, advisories = modern_rows(printed)
        meeting = fallback_date.isoformat()
    if not meeting:
        return baseline

    day = date.fromisoformat(meeting)
    extras = []
    if offline:
        present = {(claim["project"], claim["quote"]) for claim in baseline["claims"]}
        for row in baseline["rows"]:
            for quote, lines in sentences(row["lines"], PHYSICAL_SENTENCE):
                if (row["project"], quote) not in present and (claim := offline_claim(quote, lines, row["project"], day)):
                    extras.append(claim)
    if unheaded:
        for block in contiguous_notes(advisories):
            for quote, lines in sentences(block):
                if claim := unheaded_claim(quote, lines, day):
                    extras.append(claim)
    if not extras:
        return baseline

    return {**{key: value for key, value in baseline.items() if key != "error"}, "meeting_date": meeting,
            "advisories": advisories, "claims": [*baseline["claims"], *extras]}
