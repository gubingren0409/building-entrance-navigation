"""Bind additional road ranges and abutter clauses to already verified claims."""
import re

from harvard_evidence_verifier import norm_entity
from harvard_indexed_evidence import line_evidence
from harvard_literal_atoms import ROAD_NAME, ROAD_SUFFIXES, compile_atoms
from harvard_temporal_ownership import clauses, enclosing


LINEAR = {"road_segment", "sidewalk", "crosswalk"}
SUBJECT_TO_ACTION = re.compile(
    r"\s*(?:(?:right|left|eastbound|westbound|northbound|southbound|will|be|would|is|was|are|were|"
    r"remain|temporarily|scheduled|to|fully|partially)\s+)*", re.I)
TRAFFIC = r"(?:(?:all|through|thru|vehicular|motor(?: vehicle)?|foot|pedestrian|bicycle|local)\s+)*traffic"
ACTION_TO_BOUND = re.compile(rf"\s*(?:(?:to|for)\s+(?:{TRAFFIC}|(?:all\s+)?(?:vehicles?|pedestrians?|cyclists?)))?\s*", re.I)
ALL_EXCEPT = re.compile(rf"\s*(?:to|for)\s+(?:all(?:\s+{TRAFFIC})?|{TRAFFIC})\s+(?P<exception>except\s+(?:for\s+)?(?:local\s+)?abutters)\b", re.I)
MAINTAINED_ACCESS = re.compile(r"(?:,\s*(?:but|however)\s*,?\s+)(?P<exception>access\s+will\s+be\s+maintained\s+for\s+(?:local\s+)?abutters)\b", re.I)
CLAUSE_END = re.compile(r"\s*[.,;]?\s*")
SUFFIX_TO_SINGULAR = {**{key: key for key in ROAD_SUFFIXES}, **{value: key for key, value in ROAD_SUFFIXES.items()}}
COMMON_ABBREVIATIONS = {"street":"st", "avenue":"ave", "road":"rd", "drive":"dr", "lane":"ln",
                        "place":"pl", "court":"ct", "boulevard":"blvd"}


def road_parts(name):
    stem, _, suffix = name.strip().rpartition(" ")
    kind = SUFFIX_TO_SINGULAR.get(suffix.casefold().rstrip("."))
    if kind is None:
        kind = next((key for key, abbreviation in COMMON_ABBREVIATIONS.items()
                     if suffix.casefold().rstrip(".") == abbreviation), None)
    forbidden = {"between", "from", "and", "to", "or", "via", *SUFFIX_TO_SINGULAR}
    if kind and ROAD_NAME.fullmatch(stem) and not set(stem.casefold().split()) & forbidden:
        return stem, kind
    return None


def subject_bound_region(row, frame, text, regions):
    line = frame["event_line"]
    if frame["site_line"] != line:
        return None
    event, site = row["anchors"]["event"], row["anchors"]["site"]
    owner = enclosing(regions, line, event)
    if (owner is None or site[0] < owner[0] or site[1] > event[0]
            or not SUBJECT_TO_ACTION.fullmatch(text[site[1]:event[0]])):
        return None
    return owner


def suffix_pattern(kind):
    return rf"(?:{kind}s?|{COMMON_ABBREVIATIONS[kind]}\.?)"


def post_predicate_bounds(row, frame, text, regions):
    if row["action"] not in {"CLOSE", "LIMIT_ENTRY"} or row["scope"] not in LINEAR or row["segment"]:
        return None
    bounds = frame["bounds"]
    line = frame["event_line"]
    if len(bounds) != 2 or frame["bounds_line"] != line:
        return None
    owner = subject_bound_region(row, frame, text, regions)
    first, second = (road_parts(name) for name in bounds)
    if not owner or not first or not second or first[0].casefold() == second[0].casefold():
        return None
    stem_a, type_a = first
    stem_b, type_b = second
    tail_a = rf"\s+(?P<a_suffix>{suffix_pattern(type_a)})"
    if type_a == type_b:
        tail_a = "(?:" + tail_a + ")?"
    pattern = re.compile(rf"\b(?P<intro>between|from)\s+(?P<a>{re.escape(stem_a)}{tail_a})\s+"
                         rf"(?P<join>and|to)\s+(?P<b>{re.escape(stem_b)}\s+(?P<b_suffix>{suffix_pattern(type_b)}))"
                         r"(?=$|[\s,;.])(?!\s*,?\s+(?:and|or|to|via)\b)", re.I)
    event_end = row["anchors"]["event"][1]
    fragment = text[event_end:owner[1]]
    matches = [m for m in pattern.finditer(fragment)
               if (m["intro"].casefold(), m["join"].casefold()) in {("between", "and"), ("from", "to")}]
    if len(matches) != 1 or not ACTION_TO_BOUND.fullmatch(fragment[:matches[0].start()]):
        return None
    match = matches[0]
    if not match["a_suffix"] and match["b_suffix"].casefold() != ROAD_SUFFIXES[type_b]:
        return None
    spans = [[event_end + match.start(group), event_end + match.end(group)] for group in ("a", "b")]
    return {"rule": "post_predicate_road_range", "names": [match["a"], match["b"]], "spans": spans,
            "expanded": [stem_a + " " + type_a, stem_b + " " + type_b],
            "scope_span": [event_end + match.start(), event_end + match.end()]}


def same_clause_exception(row, frame, text, regions):
    owner = subject_bound_region(row, frame, text, regions)
    if owner is None:
        return None
    end = row["anchors"]["event"][1]
    tail = text[end:owner[1]]
    match = ALL_EXCEPT.match(tail)
    if match:
        kind = "except"
    else:
        match = MAINTAINED_ACCESS.search(tail)
        if not match or not ACTION_TO_BOUND.fullmatch(tail[:match.start()]):
            return None
        kind = "access_preserved"
    rest = tail[match.end():]
    if not CLAUSE_END.fullmatch(rest):
        bounds = row["anchors"].get("bounds", ())
        if len(bounds) != 2 or not (end + match.end() < bounds[0][0] < bounds[1][0] < owner[1]):
            return None
        intro = text[end + match.end():bounds[0][0]].strip().casefold()
        join = text[bounds[0][1]:bounds[1][0]].strip().casefold()
        if (intro, join) not in {("between", "and"), ("from", "to")} or not CLAUSE_END.fullmatch(text[bounds[1][1]:owner[1]]):
            return None
    return {"rule": "same_clause_abutters", "kind": kind,
            "span": [end + match.start("exception"), end + match.end("exception")]}


def adjacent_exception(row, frame, lines, regions, frames):
    """Bind an explicit next-line road anaphor, keeping parking separate."""
    if row["action"] != "CLOSE" or row["scope"] != "road_segment" or row["segment"]:
        return None
    line = frame["event_line"]
    if frame["site_line"] != line:
        return None
    site = row["anchors"]["site"]
    event = row["anchors"]["event"]
    owner = enclosing(regions, line, event)
    road = road_parts(row["target"])
    if owner is None or not road or not (owner[0] <= site[0] < site[1] <= owner[1]):
        return None
    if len(regions[line]) != 1 or re.search(r"\b(?:if|unless|except|but|or|detour)\b", owner[2], re.I):
        return None
    targets = {(f["event_line"], f["event_quote"], norm_entity(f["site"])) for f in frames
               if f["action"] in {"CLOSE", "LIMIT_ENTRY"} and f["event_line"] == line}
    if targets != {(line, frame["event_quote"], norm_entity(row["target"]))} or line + 1 not in lines:
        return None
    start, next_line = lines[line + 1]
    stem, kind = road
    pattern = re.compile(rf"\s*the street(?:\s+and\s+(?:the\s+)?parking lots\s+on\s+{re.escape(stem)}"
                         rf"(?:\s+{suffix_pattern(kind)})?)?\s+(?:will be|is)\s+"
                         r"(?P<exception>open to (?:local )?abutters only)\s*[.]?\s*", re.I)
    match = pattern.fullmatch(next_line)
    if match is None:
        return None
    span = [start + match.start("exception"), start + match.end("exception")]
    siblings = [child for child in frames if child["action"] in {"OPEN", "LIMIT_ENTRY"}
                and child["scope"] == "road_segment" and child["event_line"] == line + 1
                and norm_entity(child["site"]) == norm_entity(row["target"])
                and line_evidence(lines, line + 1, child["event_quote"]) == span]
    if len(siblings) != 1:
        return None
    return {"rule": "adjacent_road_anaphor", "kind": "only", "span": span, "antecedent_span": site}


def compile_bound_restriction(item, lines, legacy, broad, supported, frame, frames, *, ranges, exceptions):
    row, error = compile_atoms(item, lines, legacy, broad, supported, frame)
    if row is None or not (ranges or exceptions):
        return row, error
    text = item["text"]
    regions = clauses(lines)
    changes = {}
    if ranges and (bounds := post_predicate_bounds(row, frame, text, regions)):
        row["segment"] = bounds["names"]
        row["anchors"]["bounds"] = bounds["spans"]
        row["uncertainty"] = [value for value in row["uncertainty"] if value != "unsupported_bounds_omitted"]
        changes["segment"] = bounds
    if exceptions and row["scope"] == "road_segment" and row["action"] in {"CLOSE", "LIMIT_ENTRY"} and not row["permission"]:
        exception = same_clause_exception(row, frame, text, regions) or adjacent_exception(row, frame, lines, regions, frames)
        if exception:
            row["permission"] = "abutters"
            row["anchors"]["permission"] = exception["span"]
            changes["permission"] = exception
    if changes:
        row["bound_evidence"] = changes
    return row, None
