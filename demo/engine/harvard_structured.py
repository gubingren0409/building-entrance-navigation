"""Scope-aware interpretation of English public pedestrian-access notices.

Use the affected clause subject before interpreting a proper-name anchor. Unknown
entities can yield source claims, but the routing layer still requires a reviewed
geometry. Parsing raw notices and assigning map identities are separate steps.
"""
from dataclasses import replace
from datetime import date, time
import re

from harvard_hks_access import contact_door_targets
from harvard_notices import (
    CLOCK, Claim, LAMONT_DOOR_NAMES, LAMONT_STANDARD_DIRECTIVE, MONTHS, at, claim_key, clock, extract, first_date,
)


NAMED_GATES = r"(?:Morgan|Widener|Wadsworth|Class of 1857|Johnston|(?:Peter J\.? Solomon|Solomon))\s+Gate"
GATE_HEAD = rf"^(?:the\s+)?(?:Harvard Yard(?:['’]s)?\s+)?{NAMED_GATES}(?:\s*(?:,?\s+and|,|&)\s+(?:the\s+)?{NAMED_GATES})*$"
NOUNS = (
    ("service", r"(?:office|department|service\s+(?:point|desk)|reading room|stacks|cafe|cafeteria)"),
    ("parking", r"(?:garage|park(?:ing)?\s+lot|parking facility|lot\s+\d+)"),
    ("stairway", r"(?:steps|stairway|stairs)"),
    ("crosswalk", r"(?:crosswalks?|pedestrian crossings?)"),
    ("sidewalk", r"(?:sidewalks?|footpaths?|footways?|walkways?|pedestrian path)"),
    ("door", r"(?:entrances?|doors?)"),
    ("gate", GATE_HEAD),
    ("yard_entry", r"(?:yard gates?|Harvard Yard)"),
    ("park", r"(?:[A-Z][\w'’.-]+\s+){1,4}Park\b"),
    ("building", r"(?:[A-Z][\w'’.-]+\s+){1,5}(?:Library|Hall|Hotel|House)\b"),
)
SUBJECT = re.compile(
    r"(?P<subject>(?:\bMass\.\s+Ave\.?|\bPeter J\.|[^.!?\n]){2,130}?)\s+"
    r"(?P<verb>will\s+(?:temporarily\s+|also\s+)?(?:be\s+)?(?:close[ds]?|reopen(?:ed)?)"
    r"|(?:is|are|was|were)\s+(?:scheduled to\s+)?(?:close[ds]?|reopen(?:ed|ing)?)"
    r"|(?:must|should)\s+remain\s+closed)\b", re.I,
)
NAMED_REOPEN = re.compile(
    r"\b(?:reopening|re-opening) of\s+(?P<name>(?:[A-Z][\w’'-]*\s+){1,5}(?:Park|Library|Bridge|Trail|Street|Walk))\b"
)
PERMISSION = re.compile(
    r"\b(?:tickets?|credentials|(?:Harvard\s+)?ID(?: cards?)?)\s+"
    r"(?:are|is|will be)\s+required\s+to\s+enter\s+(?P<target>Harvard Yard)\b", re.I
)
WORKSITE = re.compile(
    r"\b(?:sidewalk|footpath|walkway)\b[^.\n]{0,105}"
    r"\b(?:falls?|lies?|is)\s+(?:now\s+)?(?:within|inside)\b[^.\n]{0,65}"
    r"\b(?:site|construction|work)\s+fenc(?:e|ing)\b", re.I
)
DETOUR = re.compile(r"\bpedestrians?\s+(?:are\s+)?(?:directed|must|should)\b[^.\n]{0,90}\b(?:instead|sidewalk|detour|cross)\b", re.I)
MONTH_DAY = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})\b", re.I)
NEGATED = re.compile(r"\b(?:not|never|no longer|would|may|might|if|unless|previously)\b", re.I)
SAME_DAY_CLOCK = re.compile(r"\bfrom\s+" + CLOCK + r"\s*(?:to|[–—-])\s*" + CLOCK,re.I)
STANDARD_DOOR_INSTRUCTION = re.compile(
    r"(?:Please\s+)?Use the (?:Lamont Library['’]s\s+)?Quincy Street standard door instead[.!]?", re.I,
)
RESTORED_CLOCK = re.compile(r"\bat\s+" + CLOCK, re.I)
DOOR_MAINTENANCE_CAUSE = re.compile(r"\b(?:for|due to|after)\s+(construction|maintenance|repairs|renovations)\b", re.I)
QUINCY_APPROACH_NOUN = r"(?:sidewalk|ramp|approach|footpath|footway|walkway|pedestrian path|access path|entry area)"
LAMONT_QUINCY_APPROACH = re.compile(
    rf"(?:the\s+)?(?:Lamont Library(?:['’]s)?\s+Quincy Street\s+{QUINCY_APPROACH_NOUN}"
    rf"|Quincy Street\s+{QUINCY_APPROACH_NOUN}\s+(?:at|by|outside)\s+Lamont Library)", re.I,
)


def words(name):
    return re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")


def facility(subject):
    """Classify by grammatical head before using a venue in a prepositional complement."""
    if "," in subject and re.match(r"(?:in|during|following|before|after|while|as|starting)\b", subject.strip(), re.I):
        subject = subject.rsplit(",", 1)[-1]
    head = re.split(r"\b(?:in|at|under|beneath|by|near|outside|within)\b", subject, maxsplit=1, flags=re.I)[0].strip()
    for scope, pattern in NOUNS:
        if re.search(pattern, head, re.I):
            return scope, head
    return None, head


def matched_date(fragment):
    found = first_date(fragment)
    return at(found, time()) if found else None


def named_gate_targets(subject):
    targets = []
    for name in re.findall(NAMED_GATES, subject, re.I):
        name = name.casefold()
        if "solomon" in name:
            targets.append("solomon_gate")
        elif "wadsworth" in name or "1857" in name:
            targets.append("wadsworth_gate")
        elif "johnston" in name:
            targets.append("johnston_gate")
        else:
            targets.append("morgan_gate")
    return list(dict.fromkeys(targets))


def target_from(subject, scope):
    if scope == "yard_entry":
        return "yard"
    if scope in {"gate","sidewalk"} and (gates := named_gate_targets(subject)):
        if scope == "gate" or len(gates) == 1:
            return gates[0]
    parent_sites = {"lamont library": "lamont", "widener library": "widener", "houghton library": "houghton"}
    for label, key in parent_sites.items():
        if label in subject.lower() and scope in {"door", "service", "stairway", "building"}:
            return key
    proper = re.search(r"(?:[A-Z][\w'’.-]+\s+){1,6}(?:Park|Library|House|Hall|Street|Hotel|Trail|Bridge)", subject)
    if proper:
        return words(re.sub(r"^The\s+", "", proper[0], flags=re.I))
    lot = re.search(r"\blot\s+(\d+)\b", subject, re.I)
    if lot:
        return f"lot_{lot[1]}"
    return words(subject)


def interpret(text, url, *, observed_at=None, scope_guard=True, contextual=True):
    base = extract(text, url, observed_at=observed_at)
    output = []
    for item in base:
        snippet = text[item.evidence_start:item.evidence_end]
        match = SUBJECT.search(snippet)
        if scope_guard and match and item.scope == "building":
            scope, _ = facility(match["subject"])
            if scope in {"service", "parking", "sidewalk", "stairway", "door"}:
                continue
        output.append(item)

    def add(target, action, scope, mode, start, span, *, phase="announced", end=None, permission=None,
            subject="", precision=None, reason=None):
        key = claim_key(target,scope,subject)
        if not target:
            return
        existing = [i for i, claim in enumerate(output) if claim.key == key and claim.action == action]
        if existing:
            if len(existing) == 1 and start is not None:
                index = existing[0]
                claim = output[index]
                if (claim.evidence_start, claim.evidence_end) == span:
                    if claim.start is None:
                        output[index] = replace(claim, start=start, precision=precision or "day", end=end,
                                                reason=reason or claim.reason)
                    elif (scope == "door" and precision == "minute" and claim.precision == "day"
                          and claim.end is None and claim.start.date() == start.date()):
                        output[index] = replace(claim, start=start, end=end, precision=precision,
                                                reason=reason or claim.reason)
            return
        precision = precision or ("day" if start else "unknown")
        output.append(Claim(key, action, target, scope, mode, phase, start, end,
                            precision, reason, permission, (), url, observed_at, None, *span))

    if not contextual:
        return output

    for line in re.finditer(r"[^\n]+", text):
        snippet = line[0]
        for m in SUBJECT.finditer(snippet):
            if NEGATED.search(m["subject"]):
                continue
            lamont_approach = bool(LAMONT_QUINCY_APPROACH.fullmatch(m["subject"].strip()))
            scope, head = ("sidewalk", m["subject"]) if lamont_approach else facility(m["subject"])
            if scope is None:
                continue
            tail = re.split(r"(?<=[.!?])\s+[A-Z]", snippet[m.end():], maxsplit=1)[0]
            if scope == "door" and (doors := contact_door_targets(m["subject"], url)):
                if tail.strip() in {"", "."}:
                    announced = m["verb"].lower().startswith("will")
                    action = "REOPEN" if "reopen" in m["verb"].lower() else "CLOSE"
                    for door in doors:
                        add(door, action, "door", "foot", None, line.span(),
                            phase="announced" if announced else "reported")
                continue
            if scope in {"service", "parking", "building", "sidewalk", "stairway", "door", "park", "crosswalk", "gate"}:
                target = "lamont" if lamont_approach else target_from(m["subject"], scope)
                if len(target) > 75 or len(target) < 3:
                    continue
                action = "REOPEN" if "reopen" in m["verb"].lower() else "CLOSE"
                mode = {"parking": "motor_vehicle", "sidewalk": "foot", "stairway": "foot",
                        "door": "foot", "crosswalk": "foot", "service": "foot"}.get(scope, "unknown")
                start = matched_date(tail)
                if start is None and (marked := MONTH_DAY.search(tail)):
                    published = first_date(text)
                    if published:
                        try:
                            candidate = date(published.year, MONTHS[marked[1].lower()], int(marked[2]))
                        except ValueError:
                            candidate = None
                        if candidate is not None and candidate >= published:
                            start = at(candidate, time())
                if lamont_approach:
                    if NEGATED.search(tail):
                        continue
                    until = None
                    precision = None
                    cause = DOOR_MAINTENANCE_CAUSE.search(tail)
                    if start and action == "CLOSE" and (window := SAME_DAY_CLOCK.search(tail)):
                        closes, opens = (clock(*window.groups()[offset:offset+3]) for offset in (0,3))
                        if opens > closes:
                            start, until = at(start.date(), closes), at(start.date(), opens)
                            precision = "minute"
                    elif start and action == "REOPEN" and (restored := RESTORED_CLOCK.search(tail)):
                        start = at(start.date(), clock(*restored.groups()))
                        precision = "minute"
                    add(target, action, scope, mode, start, line.span(), end=until, precision=precision,
                        reason=cause[1].capitalize() if cause else None)
                elif target in {"morgan_gate", "solomon_gate", "wadsworth_gate", "johnston_gate"} and scope in {"gate", "sidewalk"}:
                    if NEGATED.search(tail):
                        continue
                    if scope == "gate":
                        if re.search(r"\b(?:pedestrians?|foot traffic|people (?:walking|on foot))\b",tail,re.I):
                            mode = "foot"
                        elif re.search(r"\b(?:to|for) (?:motor vehicle traffic|vehicular traffic|(?:motor )?vehicles)\b",tail,re.I):
                            mode = "motor_vehicle"
                    cause = re.search(r"\b(?:for|due to)\s+(construction|maintenance|repairs|renovations)\b",tail,re.I)
                    until = None
                    granularity = None
                    if start and (window := SAME_DAY_CLOCK.search(tail)):
                        closes, opens = (clock(*window.groups()[offset:offset+3]) for offset in (0,3))
                        if opens > closes:
                            start,until = at(start.date(),closes),at(start.date(),opens)
                            granularity = "minute"
                        else:
                            start = None
                    for gate in named_gate_targets(m["subject"]):
                        add(gate,action,scope,mode,start,line.span(),subject=m["subject"],end=until,
                            phase="announced" if m["verb"].lower().startswith("will") else "reported",
                            precision=granularity,reason=cause[1].capitalize() if cause else None)
                elif (scope == "door" and start and action == "CLOSE" and not NEGATED.search(tail)
                      and (door_key := claim_key(target, scope, m["subject"]))
                      in {"widener:door:main", "widener:door:mass_ave", *LAMONT_DOOR_NAMES}
                      and (window := SAME_DAY_CLOCK.search(tail))):
                    closes, opens = (clock(*window.groups()[offset:offset+3]) for offset in (0,3))
                    if opens > closes:
                        begins, ends = at(start.date(), closes), at(start.date(), opens)
                        cause = DOOR_MAINTENANCE_CAUSE.search(tail)
                        add(target, action, scope, mode, begins, line.span(), subject=m["subject"], end=ends,
                            precision="minute", reason=cause[1].capitalize() if cause else None)
                        companion = snippet[m.end() + len(tail):].strip()
                        if not companion:
                            companion = text[line.end():].lstrip().split("\n", 1)[0].strip()
                        if door_key == "lamont:door:automatic" and STANDARD_DOOR_INSTRUCTION.fullmatch(companion):
                            add("lamont", LAMONT_STANDARD_DIRECTIVE, "door", "foot", begins, line.span(),
                                subject="Lamont Library's Quincy Street standard door", end=ends, precision="minute")
                    elif door_key in LAMONT_DOOR_NAMES:
                        add(target, action, scope, mode, start, line.span(), subject="Lamont Library entrance")
                elif (scope == "door" and start and action == "REOPEN" and not NEGATED.search(tail)
                      and claim_key(target, scope, m["subject"]) in LAMONT_DOOR_NAMES
                      and (restored := RESTORED_CLOCK.search(tail))):
                    cause = DOOR_MAINTENANCE_CAUSE.search(tail)
                    add(target, action, scope, mode, at(start.date(), clock(*restored.groups())), line.span(),
                        subject=m["subject"], precision="minute", reason=cause[1].capitalize() if cause else None)
                else:
                    subject = m["subject"]
                    if claim_key(target, scope, subject) in LAMONT_DOOR_NAMES:
                        # A named door with an ambiguous time or condition does not establish a usable alternate.
                        subject = "Lamont Library entrance"
                    add(target, action, scope, mode, start, line.span(), subject=subject)
        if (m := NAMED_REOPEN.search(snippet)):
            tail = snippet[m.end():]
            if not NEGATED.search(tail):
                target = target_from(m["name"], "park")
                surrounding = text[line.end():line.end()+450].lower()
                mode = "foot_and_bicycle" if ("walk" in surrounding and "bicycl" in surrounding) else "unknown"
                add(target, "REOPEN", "park", mode, matched_date(tail), line.span())
        if (m := PERMISSION.search(snippet)):
            credential = "ticket" if "ticket" in m[0].lower() else "credential"
            add("yard", "LIMIT_ENTRY", "yard_entry", "foot", None, line.span(), permission=credential)
        if WORKSITE.search(snippet):
            following = text[line.end():line.end()+170]
            if DETOUR.search(snippet + following):
                location = re.search(r"\(([^)]+)\)", snippet)
                candidate = words(location[1]) if location else "named_sidewalk_unresolved"
                add(candidate, "CLOSE", "sidewalk", "foot", None, line.span(), phase="reported")
    return output
