"""Compare reviewed PDF candidate enrichment against the frozen row detector."""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import re
from time import perf_counter_ns

from harvard_city_minutes_trial import CLAUSE, ROAD, run_manifest
from harvard_notices import MONTHS


ARMS = {"baseline": (False, False), "facility_link": (True, False),
        "time_attachment": (False, True), "combined": (True, True)}
WALK = re.compile(r"\b(?:sidewalks?|walkways?|footpaths?|crosswalks?|pedestrian crossings?)\b", re.I)
RESTRICTION = re.compile(r"\b(?:within|inside)\s+(?:the\s+)?(?:site|work(?:\s+zone)?|construction)\s+fenc(?:e|ing)\b"
                         r"|\bfenced off\b|\b(?:shut\s?down|clos(?:ed|ure)|blocked|unavailable)\b", re.I)
CAUTION = re.compile(r"\b(?:and|or)\s+(?:the\s+)?(?:sidewalks?|walkways?|crosswalks?|lanes?|roadways?)\b"
                     r"|\b(?:may|might|unless|if|no longer|not|open to pedestrians|previously|formerly|last week|proposed)\b", re.I)
DIVERSION = re.compile(r"^\s*(?:pedestrians?|foot traffic|people walking)\s+(?:are\s+|is\s+)?(?:being\s+)?"
                       r"(?:directed|diverted|routed|rerouted)\s+(?:(?:to\s+)?use\s+|to\s+|via\s+|onto\s+)"
                       r"(?P<destination>[^.;!?]+)", re.I)
SIDE = re.compile(r"\b(?:north|south|east|west|riverside|river|inland|campus)\s+side\b", re.I)
DATE_WORDS = {**MONTHS, **{key[:3]: val for key, val in MONTHS.items()}, "sept": 9}
WEEKDAYS = {name: index for index, name in enumerate(
    "monday tuesday wednesday thursday friday saturday sunday".split())}
DAY_NAME = "|".join(WEEKDAYS)
MONTH_NAME = "|".join(sorted(DATE_WORDS, key=len, reverse=True))
DAY = re.compile(rf"(?:(?P<weekday>{DAY_NAME}),?\s+)?(?P<month>{MONTH_NAME})\.?\s+"
                 r"(?P<day>\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(?P<year>20\d\d)\b)?", re.I)
LIST_JOIN = re.compile(r"\s*(?:,\s*(?:and\s+)?|and\s+)", re.I)
PREDICATE = re.compile(r"\b(?:clos(?:ed|ures?)|shut\s?down|re[- ]?open(?:s|ed)?|blocked)\b", re.I)
INTRO = re.compile(r"\s*(?:on\s+|starting\s+on\s+|starting\s+|beginning\s+)?", re.I)
END_ONLY = re.compile(rf"\s*(?:through\s+)(?P<weekday>{DAY_NAME})\b", re.I)
DURATION = re.compile(r"\s+for\s+(?P<minimum>at least\s+)?(?P<count>a|an|one|two|three|four|\d+)\s+"
                      r"(?P<unit>days?|weeks?|months?)\b", re.I)
CADENCE = re.compile(r"\s+(?:during\s+)?(?P<period>regular work(?:ing)? hours|work(?:ing)? hours|weekdays?|weekends?)"
                     r"(?:\s+and\s+(?P<also>some\s+(?:saturdays?|sundays?)|saturdays?|sundays?))?\b", re.I)
ACTIVITY = re.compile(r"\b(?:trucks?|deliveries|generator|paving|curb work|excavation|mobilization|equipment)\s+"
                      r"(?:will\s+|is\s+|are\s+)?(?:arrive|start|begin|run|depart|occur)\b", re.I)


def link_facility(quote, preceding):
    """Require an explicit impacted foot facility before a pedestrian diversion."""
    detour = DIVERSION.match(quote)
    if not detour or not preceding or CAUTION.search(preceding):
        return None
    facilities = list(WALK.finditer(preceding))
    roads = list(ROAD.finditer(preceding))
    if len(facilities) != 1 or len(roads) > 1 or not RESTRICTION.search(preceding):
        return None
    named = facilities[0][0].casefold()
    scope = "crosswalk" if named.startswith(("crosswalk", "pedestrian crossing")) else "sidewalk"
    road = roads[0][0].strip().rstrip(".") if roads else None
    side = SIDE.search(preceding)
    side_quote = side[0] if side else None
    if road and not side_quote:
        side = re.search(rf"{re.escape(road)}\s+side\b", preceding, re.I)
        side_quote = side[0] if side else None
    return {"scope": scope, "road": road, "side": side_quote,
            "affected_quote": preceding, "detour_quote": quote, "detour_destination": detour["destination"].strip()}


def calendar_day(token, meeting):
    month = DATE_WORDS[token["month"].casefold()]
    years = (int(token["year"]),) if token["year"] else range(meeting.year - 1, meeting.year + 2)
    matches = []
    for year in years:
        try:
            value = date(year, month, int(token["day"]))
        except ValueError:
            continue
        if not token["year"] and abs((meeting - value).days) > 92:
            continue
        if not token["weekday"] or value.weekday() == WEEKDAYS[token["weekday"].casefold()]:
            matches.append(value)
    return matches[0] if len(matches) == 1 else None


def dated_days(tail, meeting):
    start = INTRO.match(tail).end()
    hit = DAY.match(tail, start)
    if not hit:
        return None
    tokens = [hit]
    while (joiner := LIST_JOIN.match(tail, tokens[-1].end())) and (extra := DAY.match(tail, joiner.end())):
        tokens.append(extra)
    suffix = tail[tokens[-1].end():]
    if re.match(r"\s*(?:through|to|or)\b|\s*[-–—]|\s+and\s+(?:" + DAY_NAME + r")\b", suffix, re.I):
        return None
    values = [calendar_day(token, meeting) for token in tokens]
    if None in values or len(set(values)) != len(values):
        return None
    return {"kind": "calendar_days", "dates": [value.isoformat() for value in values],
            "hours": None, "quote": tail[start:tokens[-1].end()].strip()}


def attached_schedule(quote, meeting):
    """Normalize date or duration only when it follows the access predicate."""
    for verb in PREDICATE.finditer(quote):
        prefix, tail = quote[:verb.start()], quote[verb.end():]
        if ACTIVITY.search(prefix.rsplit(".", 1)[-1]) or re.search(r"\b(?:no|not|never)\s*$", prefix, re.I):
            continue
        if timing := dated_days(tail, meeting):
            return timing
        if end := END_ONLY.match(tail):
            delta = (WEEKDAYS[end["weekday"].casefold()] - meeting.weekday()) % 7
            if delta:
                return {"kind": "relative_end_day", "end_day": (meeting + timedelta(days=delta)).isoformat(),
                        "end_inclusive": True, "hours": None, "quote": end[0].strip()}
        if duration := DURATION.match(tail):
            cadence = CADENCE.match(tail, duration.end())
            return {"kind": "qualified_duration", "duration": duration[0].strip(),
                    "minimum_duration": bool(duration["minimum"]),
                    "period": cadence["period"] if cadence else None, "also": cadence["also"] if cadence else None,
                    "hours": None, "quote": tail[:cadence.end() if cadence else duration.end()].strip()}
    return None


def contexts_from(rows):
    contexts = {}
    for row in rows:
        text = " ".join(line["text"] for line in row["lines"])
        previous = None
        for clause in CLAUSE.finditer(text):
            quote = clause[0].strip()
            key = row["project"], quote
            # Ambiguous duplicate evidence does not warrant a cross-sentence binding.
            contexts[key] = None if key in contexts else previous
            previous = quote
    return contexts


def enrich(claims, rows, meeting, *, location, timing):
    contexts = contexts_from(rows) if location else {}
    output = []
    for original in claims:
        claim = original.copy()
        quote = claim["quote"]
        if location and claim["action"] == "DIVERT" and claim["modes"] == ["foot"]:
            previous = contexts.get((claim["project"], quote))
            if evidence := link_facility(quote, previous):
                claim.update(scope=evidence["scope"], road=evidence["road"], facility_link=evidence)
            elif detour := DIVERSION.match(quote):
                claim.update(scope="pedestrian_route", road=None, detour_destination=detour["destination"].strip())
        if timing and claim["action"] in {"CLOSE", "REOPEN"} and claim["modes"] == ["foot"]:
            if schedule := attached_schedule(quote, meeting):
                claim.update(time_kind=schedule["kind"], time_evidence=schedule["quote"], schedule=schedule)
        output.append(claim)
    return output


def run(path):
    docs = run_manifest(path)
    for doc in docs:
        if not doc["arms"]:
            continue
        baseline = doc["arms"]["same_rules_row"]
        meeting = date.fromisoformat(doc["meeting_date"])
        arms = {}
        for name, (location, timing) in ARMS.items():
            start = perf_counter_ns()
            result = enrich(baseline["claims"], doc["rows"], meeting, location=location, timing=timing)
            json.dumps(result, ensure_ascii=False, allow_nan=False)
            arms[name] = {"claims": result, "enrich_and_encode_ns": perf_counter_ns() - start}
        doc["grouped_base_extract_and_encode_ns"] = baseline["extract_and_encode_ns"]
        doc["arms"] = arms
    return docs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    docs = run(args.manifest.resolve())
    args.output.write_text(json.dumps(docs, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
