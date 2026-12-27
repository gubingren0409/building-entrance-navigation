"""Restore a few independently anchored fields from already selected frames."""
import re

from harvard_calendar_context import compile_with_calendar_context
from harvard_indexed_evidence import line_evidence
from harvard_temporal_ownership import ACCESS_PREDICATE, clauses, enclosing


ROAD_SUFFIXES = {"street": "streets", "avenue": "avenues", "road": "roads", "drive": "drives",
                 "lane": "lanes", "place": "places", "court": "courts", "boulevard": "boulevards"}
ROAD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.-]*(?: [A-Za-z0-9][A-Za-z0-9'’.-]*){0,4}")
MOTOR = re.compile(r"\bvehicular\b", re.I)
OTHER_ACTOR = re.compile(r"\b(?:foot|pedestrians?|bicycl\w+|cyclists?)\b", re.I)
CONTRAST = re.compile(r"\b(?:but|while|however|except|although|yet|unless|without|not)\b", re.I)
PERMISSION = re.compile(
    r"(?:\b(?:open|access(?:ible)?|available)\s+(?:only\s+)?(?:to|for)\s+(?:local\s+)?abutters\b"
    r"|\bexcept(?:\s+(?:for|to))?\s+(?:local\s+)?abutters\b"
    r"|\babutters\s+(?:only\s+)?(?:may|can|will be allowed to)\s+(?:enter|access|pass|proceed)\b"
    r"|\b(?:for\s+)?abutters\s+only\b)", re.I)


def access_local(span, line, event, regions, text):
    region = enclosing(regions, line, span)
    if region is None or region != enclosing(regions, line, event):
        return None
    if span[1] <= event[0]:
        return text[span[1]:event[0]]
    if event[1] <= span[0]:
        return text[event[1]:span[0]]
    return ""


def split_street(value):
    stem, _, suffix = value.strip().rpartition(" ")
    suffix = suffix.casefold()
    if suffix in ROAD_SUFFIXES and ROAD_NAME.fullmatch(stem):
        if not set(stem.casefold().split()) & {"between", "from", "and", "to", *ROAD_SUFFIXES, *ROAD_SUFFIXES.values()}:
            return stem, suffix
    return None


def shared_bounds(result, frame, lines, regions, text):
    line = frame["bounds_line"]
    bounds = frame["bounds"]
    if not (result["scope"] in {"road_segment", "sidewalk", "crosswalk"} and len(bounds) == 2
            and line == frame["site_line"] == frame["event_line"]):
        return None
    first, second = (split_street(name) for name in bounds)
    if not first or not second or first[0].casefold() == second[0].casefold() or first[1] != second[1]:
        return None
    first_stem, suffix = first
    second_stem = second[0]
    pattern = re.compile(
        rf"\b(?P<intro>between|from)\s+(?P<first>{re.escape(first_stem)})\s+(?P<join>and|to)\s+"
        rf"(?P<second>{re.escape(second_stem)}\s+(?P<suffix>{ROAD_SUFFIXES[suffix]}))\b"
        r"(?!\s*,?\s+(?:and|or|to|via)\b)", re.I)
    base, body = lines[line]
    matches = [m for m in pattern.finditer(body) if (m["intro"].casefold(), m["join"].casefold()) in
               {("between", "and"), ("from", "to")}]
    if len(matches) != 1:
        return None
    hit = matches[0]
    phrase = [base + hit.start(), base + hit.end()]
    event = result["anchors"]["event"]
    site = result["anchors"]["site"]
    gap = access_local(phrase, line, event, regions, text)
    if gap is None or ACCESS_PREDICATE.search(gap) or CONTRAST.search(gap):
        return None
    # The spatial range must describe this exact facility, before or inside
    # its access clause, rather than a proposed parallel route after it.
    if not (site[1] <= phrase[0] <= max(site[1], event[1]) + 35
            and re.fullmatch(r"\s*(?:sidewalk\s+|segment\s+|area\s+)?", text[site[1]:phrase[0]], re.I)):
        return None
    return {"names": [hit["first"], hit["second"]], "expanded": [first_stem + " " + suffix, second_stem + " " + suffix],
            "spans": [[base + hit.start(group), base + hit.end(group)] for group in ("first", "second", "suffix")],
            "rule": "shared_plural_road_suffix"}


def compile_atoms(item, lines, legacy, broad, supported, frame):
    output, reason = compile_with_calendar_context(item, lines, legacy, broad, supported, frame, "supported")
    if output is None:
        return output, reason
    text = item["text"]
    regions = clauses(lines)
    event = output["anchors"]["event"]
    line = frame["event_line"]
    atoms = {}
    if output["action"] in {"CLOSE", "LIMIT_ENTRY", "OPEN", "REOPEN"}:
        if "motor_vehicle" in frame["mode"] and "motor_vehicle" not in output["mode"] and frame["mode_line"] == line:
            span = line_evidence(lines, line, frame["mode_quote"])
            quote = text[span[0]:span[1]] if span else ""
            gap = access_local(span, line, event, regions, text) if span else None
            if (gap is not None and MOTOR.search(quote) and not OTHER_ACTOR.search(quote) and not CONTRAST.search(quote)
                    and not CONTRAST.search(gap) and not ACCESS_PREDICATE.search(gap)):
                output["mode"] = sorted({*output["mode"], "motor_vehicle"})
                output["mode_basis"] = "explicit"
                output["mode_detail"] = None
                output["anchors"]["mode"] = span
                if set(output["mode"]) == set(frame["mode"]) and "unsupported_mode_omitted" in output["uncertainty"]:
                    output["uncertainty"].remove("unsupported_mode_omitted")
                atoms["mode"] = {"rule": "vehicular_in_access_clause", "span": span}
        if (output["action"] in {"CLOSE", "LIMIT_ENTRY"} and not output["permission"] and
                frame["permission"].strip().casefold() == "abutters"):
            span = line_evidence(lines, line, frame["permission_quote"])
            gap = access_local(span, line, event, regions, text) if span else None
            quote = text[span[0]:span[1]] if span else ""
            if (gap is not None and span[0] >= event[0] and PERMISSION.search(quote)
                    and not re.search(r"\b(?:no|not|without|unless)\b", quote, re.I)
                    and (gap == "" or re.fullmatch(r"(?:\s|,)*(?:but\s+|and\s+)?", gap, re.I))):
                output["permission"] = "abutters"
                output["anchors"]["permission"] = span
                atoms["permission"] = {"rule": "explicit_abutter_exception", "span": span}
        if not output["segment"]:
            bounds = shared_bounds(output, frame, lines, regions, text)
            if bounds:
                output["segment"] = bounds["names"]
                output["anchors"]["bounds"] = bounds["spans"][:2]
                output["uncertainty"].remove("unsupported_bounds_omitted")
                atoms["bounds"] = bounds
    if atoms:
        output["literal_atoms"] = atoms
    return output, reason
