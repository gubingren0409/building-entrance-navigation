"""Evidence-bearing access schedule revisions, for operator review."""
from dataclasses import dataclass
import re

from harvard_indexed_evidence import numbered_lines
from harvard_structured import interpret
from harvard_temporal_ownership import clauses


WALKING = re.compile(
    r"\b(?:sidewalks?|crosswalks?|footpaths?|footbridges?|walkways?|"
    r"pedestrian (?:paths?|access|traffic|routes?|ramps?|detours?|crossings?|bridges?|gates?|entrances?)|"
    r"(?:shared|multi)[- ]use (?:paths?|trails?)|foot traffic|people walking)\b", re.I,
)
STREET = re.compile(r"\b(?:roadways?|roads?|streets?|lanes?|vehicular traffic|motor vehicle traffic)\b", re.I)
OTHER_SITE = re.compile(r"\b(?:parks?|trails?|paths?|bridges?|gates?|entrances?|doors?|libraries?|buildings?)\b", re.I)
MOTOR = re.compile(r"\b(?:motor vehicles?|vehicular traffic|vehicle traffic|motorists?|cars?|drivers?)\b", re.I)
BIKE = re.compile(r"\b(?:bicycl\w*|cyclists?|bike lanes?|cycling|cycle tracks?)\b", re.I)
FOOT_MODE = re.compile(r"\b(?:pedestrians?|walkers?|foot traffic|on foot|walking)\b", re.I)
LIBRARY_ENTRANCE = re.compile(
    r"\b(?:entrances?|doors?)\b[^.;]{0,55}\bLibrary\b"
    r"|\bLibrary(?:['’]s)?\b[^.;]{0,35}\b(?:entrances?|doors?)\b", re.I,
)
WORK_HEAD = re.compile(
    r"\b(?:work(?:day)?|construction|repairs?|retiming|reconstruction|reconstruction phase|"
    r"project|operations?|paving|resurfacing|installation|renovations?|excavation|delivery|deliveries|"
    r"event|concert|screening|parade|activity|ceremony|meeting|maintenance|start date|schedule change)\b", re.I,
)
FUTURE = re.compile(r"\b(?:will|expected to|anticipated to|scheduled to|plans? to|is to|are to)\b", re.I)
BLOCKED = re.compile(
    r"\b(?:if|unless|whether|might|could|may|would|potential(?:ly)?|proposed|pending|"
    r"possible|subject to|weather permitting|barring|not|never|no longer)\b", re.I,
)
PREDICATE = re.compile(
    r"\b(?:(?:will|would|may|might|(?:is|are|was|were)\s+(?:expected|anticipated|scheduled)\s+to|"
    r"(?:has|have|had)\s+been|(?:has|have|had|is|are|was|were))\s+)?"
    r"(?:now\s+|temporarily\s+)?(?:be\s+)?"
    r"(?P<change>re[- ]?open(?:ed|ing|s)?|(?:back\s+open|open\s+again)|"
    r"postponed|deferred|delayed|rescheduled|re-scheduled|cancelled|canceled|called off)\b",
    re.I,
)
NOMINAL = re.compile(
    r"\b(?P<change>postponement|deferment|rescheduling|re-scheduling|cancellation)\s+of\s+(?:the\s+)?", re.I,
)
CLOSURE = re.compile(r"\b(?:closur(?:e|es)|restrictions?|shutdown|access ban|detour|closed|reopening)\b", re.I)
REPLACEMENT = re.compile(r"\b(?:rescheduled|re-scheduled|moved)\s+(?:to|for|from)\b", re.I)
JOINED_REPLACEMENT = re.compile(r"^\s*(?:,?\s*and\s+)?(?:has been\s+)?(?:now\s+)?"
                               r"(?P<change>rescheduled|re-scheduled)\b", re.I)
WEEKDAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE_LITERAL = rf"(?:{MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?)"
DAY_LITERAL = rf"(?:{WEEKDAY}(?:,?\s+{DATE_LITERAL})?|{DATE_LITERAL}|(?:the\s+)?(?:end of (?:the )?(?:workday|day)|today|tomorrow))"
TIME_LITERAL = re.compile(rf"\b(?:(?:on|from|for|to|until|as of|by)\s+)?{DAY_LITERAL}\b", re.I)
SCOPE_BREAK = re.compile(r"\b(?:but|however|although|while|whereas|and\s+(?:the|this|pedestrian))\b|[;]", re.I)
SITE_TRIM = re.compile(r"\b(?:for (?:[a-z-]+\s+){0,3}(?:resurfacing|maintenance|construction|repairs)"
                       r"|due to)\b\s*|"
                       rf"\b(?:on|beginning|starting|as of|through|to|for|from)\s+(?={DAY_LITERAL})", re.I)
MODE_COMPLEMENT = re.compile(r"^\s*(?:only\s+)?(?:to|for)\s+(?P<mode>[^,;.]+)", re.I)
MATERIAL_ADVERB = re.compile(r"\b(?:announced|confirmed|said|stated|reports?)\s+that\s+", re.I)
AUTHORITY_ACTOR = re.compile(r"^(?:the\s+)?(?:city|contractor|crews?|DPW|university|Harvard|Cambridge)(?:\s|$)", re.I)
PROGRAMME = re.compile(r"\b(?:registration|screening|programme|program|service desk|ticketing|exercise|drill)\b", re.I)
EARLIER_PREDICATE = re.compile(
    r"\b(?:will|are|is|was|were|has|have|keeps?|remains?|closed|opens?|reopens?|"
    r"resumes?|starts?|begins?|ends?|continues?)\b", re.I,
)


@dataclass(frozen=True)
class Site:
    start: int
    end: int
    kind: str


def site_kind(text):
    if WALKING.search(text) or LIBRARY_ENTRANCE.search(text):
        return "walking_facility"
    if BIKE.search(text):
        return "cycling_facility"
    if STREET.search(text):
        return "street_facility"
    if OTHER_SITE.search(text):
        return "other_facility"
    return None


def classify_mode(kind, tail):
    measured = MODE_COMPLEMENT.match(tail)
    qualifier = measured["mode"] if measured else ""
    motor = MOTOR.search(qualifier)
    bike = BIKE.search(qualifier)
    foot = FOOT_MODE.search(qualifier) or WALKING.search(qualifier)
    if not (foot or bike or motor):
        foot = kind == "walking_facility"
        bike = kind == "cycling_facility"
    if foot and (motor or bike):
        return "mixed"
    if foot:
        return "foot"
    if motor:
        return "motor_vehicle"
    if bike:
        return "bicycle"
    return "unknown"


def bound_site(value, origin, *, nominal=False):
    trim = len(value) - len(value.lstrip(" \t•–—-"))
    value, origin = value[trim:], origin + trim
    end = len(value.rstrip(" \t.,:!?"))
    for cut in (SCOPE_BREAK.search(value), SITE_TRIM.search(value)):
        if cut:
            end = min(end, cut.start())
    value = value[:end].rstrip()
    if not value or len(value) > 150 or BLOCKED.search(value):
        return None
    head = re.split(r"\b(?:during|for|because|due to|which|where)\b", value, maxsplit=1, flags=re.I)[0]
    if WORK_HEAD.search(head) or PROGRAMME.search(head):
        return None
    if nominal and not CLOSURE.search(value):
        return None
    kind = site_kind(value)
    return Site(origin, origin + len(value), kind) if kind else None


def subject_bounds(fragment, stop):
    subject = fragment[:stop]
    start = 0
    preceding = list(MATERIAL_ADVERB.finditer(subject))
    if preceding:
        start = preceding[-1].end()
    if (colon := subject.rfind(":")) >= start:
        start = colon + 1
    local = subject[start:]
    if "," in local and re.match(r"^\s*(?:on|as of|due to|following|after|starting|beginning)\b", local, re.I):
        start += local.index(",") + 1
    for split in SCOPE_BREAK.finditer(subject, start):
        if EARLIER_PREDICATE.search(subject[start:split.start()]) and subject[split.end():].strip():
            start = split.end()
    return start, stop


def local_predicate(fragment, match, nominal):
    stop = match.end()
    if nominal:
        site = bound_site(fragment[stop:], stop, nominal=True)
        return site, (site.end if site else stop), (fragment[site.end:] if site else "")
    left, right = subject_bounds(fragment, match.start())
    if site := bound_site(fragment[left:right], left):
        return site, stop, fragment[stop:]
    if (match["change"].casefold() in {"reopened", "re-opened"}
            and AUTHORITY_ACTOR.search(fragment[left:right].strip())):
        site = bound_site(fragment[stop:], stop)
        return site, (site.end if site else stop), (fragment[site.end:] if site else "")
    return None, stop, ""


def event_type(change, tail, timing):
    if change.startswith(("reopened", "re-opened", "reopen", "re-open", "open", "back")):
        return "REOPEN"
    if change in {"cancelled", "canceled", "cancellation", "called off"}:
        return "CANCEL"
    if REPLACEMENT.search(change + tail) or change in {"rescheduling", "re-scheduling"}:
        return "REPLACE" if timing else None
    if change in {"rescheduled", "re-scheduled"}:
        return None
    if change in {"postponed", "deferred", "delayed", "postponement", "deferment"}:
        return "DEFER"
    return None


def revision_times(tail):
    dates = list(TIME_LITERAL.finditer(tail))
    if len(dates) == 1:
        return None, dates[0]
    if (len(dates) == 2 and dates[0][0].lower().startswith("from ")
            and dates[1][0].lower().startswith("to ")
            and not tail[dates[0].end():dates[1].start()].strip(" \t,")):
        return dates[0], dates[1]
    return None, None


def emit(fragment, offset, predicate, site, tail_start, change, predicate_end):
    tail = fragment[tail_start:]
    cut = SCOPE_BREAK.search(tail)
    if cut:
        tail = tail[:cut.start()]
    if BLOCKED.search(tail):
        return None
    prior, timing = revision_times(tail)
    kind = event_type(change, tail, timing)
    if kind is None:
        return None
    end = max(site.end, predicate_end, tail_start + (timing.end() if timing else 0))
    if qualifier := MODE_COMPLEMENT.match(tail):
        end = max(end, tail_start + qualifier.end())
    mode = classify_mode(site.kind, tail)
    phase = "planned" if FUTURE.search(predicate[0]) else "reported"
    return {
        "kind": kind, "mode": mode, "phase": phase,
        "target": fragment[site.start:site.end], "target_type": site.kind,
        "site_span": [offset + site.start, offset + site.end],
        "predicate_span": [offset + predicate.start(), offset + predicate_end],
        "evidence_span": [offset + min(site.start, predicate.start()), offset + end],
        "time_span": [offset + tail_start + timing.start(), offset + tail_start + timing.end()] if timing else None,
        "prior_time_span": [offset + tail_start + prior.start(), offset + tail_start + prior.end()] if prior else None,
        "usable_as_live_update": False,
    }


def candidate(text, *, bind_subject=True):
    """A clause-bound candidate and a matched lexical co-occurrence comparator."""
    rows = []
    for regions in clauses(numbered_lines(text)).values():
        for offset, _, fragment in regions:
            used = set()
            for pattern in (NOMINAL, PREDICATE):
                nominal = pattern is NOMINAL
                reserved = 0
                for match in pattern.finditer(fragment):
                    if match.start() < reserved:
                        continue
                    if bind_subject:
                        if BLOCKED.search(fragment[:match.start()]):
                            continue
                        site, tail_start, tail = local_predicate(fragment, match, nominal)
                    else:
                        anchor = WALKING.search(fragment) or STREET.search(fragment) or OTHER_SITE.search(fragment)
                        site = Site(anchor.start(), anchor.end(), site_kind(anchor[0])) if anchor else None
                        tail_start, tail = match.end(), fragment[match.end():]
                    if not site:
                        continue
                    change = match["change"].casefold()
                    if change.endswith("opening") and not FUTURE.search(match[0]):
                        continue
                    predicate_end = match.end()
                    if not nominal and change in {"postponed", "deferred", "delayed"}:
                        if joined := JOINED_REPLACEMENT.match(tail):
                            change = joined["change"].casefold()
                            predicate_end = reserved = tail_start + joined.end()
                    # Treat a postponed construction project separately from a postponed closure.
                    if bind_subject and change in {"postponed", "deferred", "delayed", "rescheduled", "re-scheduled",
                                                   "cancelled", "canceled", "called off"} and not CLOSURE.search(
                                                       fragment[site.start:site.end]):
                        continue
                    row = emit(fragment, offset, match, site, tail_start, change, predicate_end)
                    if row and (key := (row["kind"], tuple(row["predicate_span"]))) not in used:
                        used.add(key)
                        rows.append(row)
    return rows


def structured_baseline(text, url):
    """Project the existing production claim format into the revision task."""
    rows = []
    for claim in interpret(text, url):
        if claim.action != "REOPEN":
            continue
        span = [claim.evidence_start, claim.evidence_end]
        clause = text[slice(*span)]
        predicate = PREDICATE.search(clause)
        rows.append({
            "kind": "REOPEN", "mode": "mixed" if claim.mode == "foot_and_bicycle" else claim.mode,
            "phase": "planned" if claim.phase == "announced" else "reported",
            "target": claim.target, "target_type": claim.scope, "site_span": None,
            "predicate_span": [span[0] + predicate.start(), span[0] + predicate.end()] if predicate else None,
            "evidence_span": span, "time_span": None, "prior_time_span": None,
            "usable_as_live_update": False,
        })
    return rows
