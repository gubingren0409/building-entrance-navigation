"""Verify the owner of a source time token without changing closure scope."""
import re

from harvard_evidence_verifier import ACTION_WORDS, MODE_WORDS
from harvard_indexed_evidence import CLAUSE_BREAK, TOKEN_FIELDS, compile_frame


CLIPPING = re.compile(r"\[\s*(?:…|\.{3})\s*\]")
OTHER_TIMELINE = re.compile(
    r"\b(?:festival|concert|event|party|parade|performance|ceremony|market|celebration|music|registration)"
    r"\s+(?:(?:officially|also|will)\s+)*(?:runs?|starts?|begins?|ends?|opens?|plays?|takes?\s+place|is\s+from|hours?|times?)\b"
    r"|\b(?:step(?:ping)? down|stepped down|retir(?:e|es|ed|ing)|resign(?:s|ed|ing)?)\b"
    r"|^\s*(?:published|last updated|publication date|posted on|issued on)\b", re.I,
)
ACTIVITY_LABEL = re.compile(r"\s*(?:the\s+)?(?:festival|concert|event|party|parade|performance|ceremony|registration)\s*:?\s*", re.I)
ACCESS_PREDICATE = re.compile(r"\b(?:close[sd]?|closed|reopen(?:s|ed|ing)?|evacuat(?:e|ed|ion)|restrict(?:s|ed)?)\b", re.I)
WEATHER_ALTERNATE = re.compile(r"\b(?:rain date|weather backup|backup date|alternate date)\b", re.I)
DAY_WORDS = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|on|and|through|to)\b", re.I,
)
SCHEDULE_HEADING = re.compile(r"\b(?:closures?|restrictions?|no access|reopenings?)\s*:\s*$", re.I)
WINDOW_JOIN = re.compile(r"\s*(?:to|until|through|[-–—])\s*", re.I)


def clauses(lines):
    """Return immutable local regions separated by a stated or editorial break."""
    regions = {}
    for line, (base, text) in lines.items():
        breaks = sorted((*CLAUSE_BREAK.finditer(text), *CLIPPING.finditer(text)), key=lambda m: m.start())
        spans = [(base, base)]
        for match in breaks:
            spans.append((base + match.start(), base + match.end()))
        spans.append((base + len(text), base + len(text)))
        regions[line] = [(left, right, text[left - base:right - base]) for (_, left), (right, _) in zip(spans, spans[1:])
                         if left < right and text[left - base:right - base].strip()]
    return regions


def enclosing(regions, line, span):
    return next((row for row in regions.get(line, []) if row[0] <= span[0] < row[1]), None)


def shared_day(text, region, tokens):
    left, right, _ = region
    dates = [row["span"] for row in tokens.values()
             if row["kind"] == "date" and left <= row["span"][0] < right]
    if not dates:
        return False
    for start, end in sorted(set(map(tuple, dates)), reverse=True):
        text = text[:start - left] + " " + text[end - left:]
    return not re.search(r"[A-Za-z0-9]", DAY_WORDS.sub("", text))


def role(row, frame, accepted, lines, tokens, regions):
    owner = enclosing(regions, frame["event_line"], accepted["anchors"]["event"])
    region = enclosing(regions, row["line"], row["span"])
    if region is None or owner is None:
        return "unresolved"
    left, _, text = region
    preceding = text[:row["span"][0] - left]
    if WEATHER_ALTERNATE.search(preceding) and accepted.get("phase") != "tentative":
        return "alternate_weather_window"
    competing = list(OTHER_TIMELINE.finditer(preceding))
    if competing and (region != owner or left + competing[-1].start() >= accepted["anchors"]["event"][0]):
        return "different_activity_or_metadata"
    local_regions = regions[row["line"]]
    index = local_regions.index(region)
    if region != owner and index > 0 and ACTIVITY_LABEL.fullmatch(local_regions[index - 1][2]):
        return "different_activity_or_metadata"
    line_base, line_text = lines[row["line"]]
    mode_text = line_text if row["line"] != frame["event_line"] else text
    other_modes = {mode for mode, pattern in MODE_WORDS.items() if re.search(pattern, mode_text, re.I)}
    event_modes = set(accepted["mode"])
    if region != owner and event_modes and other_modes and event_modes.isdisjoint(other_modes):
        if ACCESS_PREDICATE.search(mode_text):
            return "different_mode_restriction"
    if region == owner:
        return "event_clause"
    schedule_block = (frame["event_line"] < row["line"] <= frame["event_line"] + 2
                      and SCHEDULE_HEADING.search(lines[frame["event_line"]][1]))
    if row["kind"] == "date" and (row["span"][0] < owner[0] or schedule_block) and shared_day(text, region, tokens):
        return "shared_date_heading"
    if (row["kind"] == "clock" and row["line"] == frame["event_line"] == frame["site_line"]
            and not line_text[:row["span"][0] - line_base].strip(" \t-*•")
            and len(ACCESS_PREDICATE.findall(line_text)) == 1 and not OTHER_TIMELINE.search(line_text)):
        return "leading_clock_in_restriction_row"
    if row["kind"] == "clock" and schedule_block:
        rest = text
        local = [token["span"] for token in tokens.values() if token["kind"] == "clock"
                 and left <= token["span"][0] < region[1]]
        for start, end in sorted(set(map(tuple, local)), reverse=True):
            rest = rest[:start - left] + " " + rest[end - left:]
        if not re.search(r"[A-Za-z0-9]", re.sub(r"\b(?:from|to|until)\b", "", rest, flags=re.I)):
            return "restriction_schedule_heading"
    return "unresolved"


SUPPORTED = {"event_clause", "shared_date_heading", "restriction_schedule_heading", "leading_clock_in_restriction_row"}


def compile_owned_frame(item, lines, tokens, frame, *, explicit_only=False):
    base, rejected = compile_frame(item, lines, tokens, frame)
    if base is None:
        return base, rejected
    regions = clauses(lines)
    withheld = {}
    conclusions = {}
    for field in TOKEN_FIELDS:
        key = frame[field]
        if not key:
            continue
        row = tokens.get(key)
        if row is None:
            continue
        verdict = role(row, frame, base, lines, tokens, regions)
        conclusions[field] = verdict
        if (verdict not in SUPPORTED and (verdict != "unresolved" or explicit_only)
                or field.endswith("_clock") and field not in base["anchors"]):
            withheld[field] = {"id": key, "reason": verdict if field in base["anchors"] else "clock_already_unverified"}
    if explicit_only and frame["start_clock"] and frame["end_clock"] and not withheld:
        left, right = tokens.get(frame["start_clock"]), tokens.get(frame["end_clock"])
        if left and right:
            gap = item["text"][left["span"][1]:right["span"][0]]
            if left["text"].casefold().endswith(("a.m", "p.m")) and gap.startswith("."):
                gap = gap[1:]
            adjacent = left["line"] == right["line"] and WINDOW_JOIN.fullmatch(
                gap
            )
            if not adjacent:
                for field in ("start_clock", "end_clock"):
                    withheld[field] = {"id": frame[field], "reason": "unproven_clock_pair"}
    if not withheld:
        return base, None
    evaluated = {**base, "anchors": {key: value for key, value in base["anchors"].items() if key not in withheld},
                 "uncertainty": [*base["uncertainty"], "time_anchor_withheld"],
                 "temporal_ownership": {"withheld": withheld, "roles": conclusions}}
    if {"start_clock", "start_date"} & withheld.keys():
        evaluated["start"] = None
        if not frame["end_date"] or frame["end_relation"] == "following_morning":
            evaluated["end"] = None
    if {"end_clock", "end_date"} & withheld.keys():
        evaluated["end"] = None
    times = [evaluated[field] for field in ("start", "end") if evaluated[field] is not None]
    evaluated["precision"] = "minute" if any("T" in value for value in times) else ("day" if times else "unknown")
    return evaluated, None
