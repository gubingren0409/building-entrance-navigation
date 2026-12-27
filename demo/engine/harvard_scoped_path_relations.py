"""Text-attached pedestrian instructions and spatial exceptions for review."""
import re

from harvard_indexed_evidence import numbered_lines
from harvard_path_access_details import CONDITIONAL_DETAIL, WALKING_FACILITY
from harvard_temporal_ownership import clauses


FOOT_SUBJECT = r"pedestrians?|pedestrian (?:traffic|travel)|people (?:walking|on foot)"
DIRECTIVE = re.compile(
    rf"\b(?P<actor>{FOOT_SUBJECT})\s+(?P<action>"
    r"(?:will be|are|must be|should be)\s+(?:detoured|diverted|rerouted|directed|redirected)\s+(?:to|via|onto|along|across)"
    r"(?:\s+(?:use|follow|take|walk along))?"
    r"|(?:are (?:advised|asked|encouraged) to|must|should|will need to|will)\s+(?:use|follow|take|cross|detour(?: via)?))"
    r"\s+(?P<destination>[^,;.!?\[\]]{3,150})(?=\s*(?:[,;.!?]|$))", re.I)
HARD_ACTION = re.compile(r"\b(?:detour(?:ed)?|diverted|rerouted|directed|redirected)\b", re.I)
ALTERNATION = re.compile(r"\b(?:opposite|other side|temporary|alternate|alternative|detour|reroute|signed route)\b", re.I)
STREET_WAYPOINT = re.compile(r"\b(?:side of|intersection|cross(?:ing)?|corner of|at)\s+(?:the\s+)?[A-Za-z0-9'-]", re.I)
PLACE_NAME = re.compile(r"\b(?:[A-Z][A-Za-z0-9’'-]*\s+){1,7}(?:Street|St|Road|Rd|Avenue|Ave|Way|Square|Plaza|Drive|Bridge|Gate)\b")
UNLOCATED = re.compile(r"\b(?:posted (?:signs?|detour)|follow signs|as directed|temporary pedestrian access)\b", re.I)
FIELD_CUES = re.compile(r"\b(?:shoreline|lower|upper|north|south|east|west|entrance|pathway|perimeter|connector|through)\b", re.I)
AREA_NAME = r"(?:[A-Z][A-Za-z0-9’'-]*\s+){1,8}(?:Park|Common|Playground|Plaza|Reservation|Garden|Green)"
CLOSURE = r"(?:will (?:temporarily )?(?:be )?clos(?:e|ed)|(?:is|are) (?:temporarily )?closed|(?:will )?remain(?:s)? closed)"
AREA_CLOSE = re.compile(rf"\b(?P<area>{AREA_NAME})\s+(?P<action>{CLOSURE})\b")
ANY_CLOSE = re.compile(rf"\b{CLOSURE}\b", re.I)
EXCLUDE = re.compile(r"\b(?:except for|with the exception of)\s+(?:the\s+)?(?P<path>[^,;.!?\[\]]{3,100})", re.I)
ADDITIONAL_SCOPE = re.compile(r"\b(?:and|or|but|unless|except|while|however|open to|closed to)\b", re.I)
LIMITED_SUBGROUP = re.compile(r"\b(?:staff|residents|abutters|permit holders|motorists|cyclists|authorized personnel)\b", re.I)


def given_path(value):
    return WALKING_FACILITY.search(value) and (FIELD_CUES.search(value) or re.search(r"\b[A-Z][a-z]+\b", value))


def directive_evidence(fragment, offset):
    if CONDITIONAL_DETAIL.search(fragment):
        return []
    results = []
    for found in DIRECTIVE.finditer(fragment):
        destination = found["destination"].strip()
        if (not HARD_ACTION.search(found["action"]) and not ALTERNATION.search(destination + " " + found["action"])):
            continue
        if (UNLOCATED.search(destination) or LIMITED_SUBGROUP.search(destination) or ADDITIONAL_SCOPE.search(destination)
                or not (given_path(destination) or STREET_WAYPOINT.search(destination) and PLACE_NAME.search(destination))):
            continue
        results.append({"kind": "announced_pedestrian_diversion", "mode": "foot", "site": None,
                        "destination": destination, "actor_span": [offset + found.start("actor"), offset + found.end("actor")],
                        "diversion_span": [offset + found.start("action"), offset + found.end("destination")],
                        "destination_span": [offset + found.start("destination"), offset + found.end("destination")],
                        "operational_time": "UNKNOWN", "method_basis": "text_directive", "mapped": False,
                        "usable_as_live_update": False})
    return results if len(results) == 1 else []


def exception_evidence(fragment, offset):
    if CONDITIONAL_DETAIL.search(fragment) or len(ANY_CLOSE.findall(fragment)) != 1:
        return None
    closures = list(AREA_CLOSE.finditer(fragment))
    exclusions = list(EXCLUDE.finditer(fragment))
    if len(closures) != 1 or len(exclusions) != 1:
        return None
    area, exclusion = closures[0], exclusions[0]
    path = exclusion["path"].strip()
    if not given_path(path) or ADDITIONAL_SCOPE.search(path) or LIMITED_SUBGROUP.search(path):
        return None
    if exclusion.end() <= area.start():
        if fragment[:exclusion.start()].strip() or not re.fullmatch(r"\s*,\s*(?:the\s+)?", fragment[exclusion.end():area.start()], re.I):
            return None
    elif exclusion.start() >= area.end():
        # A qualifier follows the same closure clause. Exclude clause chaining,
        # a second facility, or an explicit unrelated mode branch.
        middle = fragment[area.end():exclusion.start()]
        if ADDITIONAL_SCOPE.search(middle) or not re.fullmatch(r"\s*(?:(?:to|for)\s+(?:[\w'-]+\s*){1,8})?\s*,?\s*", middle, re.I):
            return None
    else:
        return None
    if not re.fullmatch(r"\s*[.!?]?\s*", fragment[max(area.end(), exclusion.end()):]):
        # A single ordinary after-clause may retain why/when without assigning
        # an operative time to the restriction.
        if not (exclusion.end() < area.start()
                and re.fullmatch(r"\s*(?:to|for)\s+[^.;!?]{3,100}[.!?]?\s*", fragment[area.end():], re.I)
                and not ADDITIONAL_SCOPE.search(fragment[area.end():])):
            return None
    return {"kind": "path_excluded_from_this_closure", "closed_area": area["area"],
            "closure_event_span": [offset + area.start("action"), offset + area.end("action")],
            "exclusion": {"site": path, "site_span": [offset + exclusion.start("path"), offset + exclusion.end("path")]},
            "independent_open_status": "UNKNOWN", "operational_time": "UNKNOWN",
            "method_basis": "text_scoped_exception", "mapped": False, "usable_as_live_update": False}


def local_affected_site(text, detail, verified):
    start = detail["actor_span"][0]
    candidates = []
    for claim in verified:
        if claim["action"] != "CLOSE" or not ("foot" in claim["mode"] or claim["scope"] in {"sidewalk", "crosswalk"}):
            continue
        anchor = claim["anchors"]["event"]
        site = claim["anchors"]["site"]
        gap = text[anchor[1]:start]
        if (max(anchor[1], site[1]) <= start and len(gap) < 110
                and re.fullmatch(r"\s*(?:to (?:pedestrians|pedestrian traffic|foot traffic))?\s*[.;,]?\s*", gap, re.I)):
            candidates.append((claim["target"], site))
    if len(candidates) == 1:
        detail["site"], detail["site_span"] = candidates[0]
        detail["site_binding"] = "adjacent_reviewed_text_clause"
    return detail


def path_relations(text, baseline, verified=()):
    """Keep the frozen detector evidence and add only explicitly anchored relations."""
    results = list(baseline)
    existing = [(row["kind"], row.get("diversion_span") or row["exclusion"]["site_span"]) for row in baseline]
    for regions in clauses(numbered_lines(text)).values():
        for left, _, fragment in regions:
            candidate = exception_evidence(fragment, left)
            additions = [local_affected_site(text, row, verified) for row in directive_evidence(fragment, left)]
            if candidate:
                additions.append(candidate)
            for row in additions:
                span = row.get("diversion_span") or row["exclusion"]["site_span"]
                if any(kind == row["kind"] and max(span[0], bounds[0]) < min(span[1], bounds[1])
                       for kind, bounds in existing):
                    continue
                existing.append((row["kind"], span))
                results.append(row)
    return results
