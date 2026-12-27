"""Refine a compiled notice object's description using literal spatial witnesses."""
import re

from harvard_evidence_verifier import norm_entity
from harvard_indexed_evidence import CLAUSE_BREAK


ROAD = r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|Way|Place|Pl\.?|Parkway|Terrace|Square)"
ROAD_NAME = rf"[A-Z][\w’'-]*(?: [A-Z][\w’'-]*){{0,5}} {ROAD}"
PAIR = rf"(?P<pair>{ROAD_NAME} (?:and|&) {ROAD_NAME})"
JUNCTION = re.compile(rf"\b(?:intersection of |intersection at |corner of ){PAIR}\b|\b{PAIR.replace('pair>', 'post>')} (?:intersection|corner)\b", re.I)
BRIDGE_HEAD = re.compile(r"\bbridge\b", re.I)
SIDE = re.compile(rf"\b(?:along|on) (?:the )?(?P<road>{ROAD_NAME}) side of (?:the )?(?P<site>\S.*)")
EXCERPT_BREAK = re.compile(r"\s*\[(?:…|\.{3})\]\s*")
NEARBY = re.compile(r"\b(?:near|nearby|by|beneath|under|approaching|adjacent to|around|(?:detour|reroute) (?:via|to)|approach(?:es)? to|(?:work|construction|festival) (?:at|on|over)|(?:room|door|gate) (?:of|in|at))\s+(?:the\s+)?$", re.I)
ACCESS = r"(?:pedestrian|bicycle|vehicle|vehicular|public|local)?\s*(?:access|traffic|travel|passage|crossing)"
MODAL = r"(?:will|would|may|can|has|have|is|are|was|were|be|been|remain(?:s)?|temporarily|fully|partially|now|again|scheduled to|expected to|set to)"
BEFORE_EVENT = re.compile(rf"\s*(?:,?\s*{MODAL}\s+)*\s*", re.I)
ACCESS_BEFORE = re.compile(rf"{ACCESS}\s+(?:along|on|at|through|across|over)\s+(?:the\s+)?$", re.I)
ACCESS_EVENT = re.compile(rf"{ACCESS}\b", re.I)
SLOT_AFTER = re.compile(r"^\s+(?:at|through|across|over|along|on)\s+(?:the\s+)?$", re.I)
CLOCK_ROW = re.compile(r"^\s*(?:\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?|\d{1,2}:\d{2})\s+", re.I)


def _gap(value):
    return EXCERPT_BREAK.sub(" ", value)


def _governed(line, event, site, action):
    """Accept simple affected-subject and explicit access-complement constructions."""
    left, right = site
    if left >= event[0] and right <= event[1]:
        chunk = line[event[0]:left]
        prefix = _gap(chunk)
        return not CLAUSE_BREAK.search(prefix) and bool(
            ACCESS_BEFORE.search(prefix) or ACCESS_EVENT.search(prefix) and SLOT_AFTER.search(prefix)
        )
    if right <= event[0]:
        prefix = _gap(line[:left])
        between = _gap(line[right:event[0]])
        if NEARBY.search(prefix) or CLAUSE_BREAK.search(between):
            return False
        if BEFORE_EVENT.fullmatch(between):
            return True
        return False
    if event[1] <= left:
        between = _gap(line[event[1]:left])
        return action in {"NOT_AFFECTED", "RESTRICT", "CLOSE", "REOPEN"} and bool(
            SLOT_AFTER.fullmatch(between) and ACCESS_EVENT.search(_gap(line[:event[1]]))
        )
    return False


def _junction(_lines, _frame, line, event, site, cross_reference):
    left, right = site
    for match in JUNCTION.finditer(line):
        group = "pair" if match["pair"] is not None else "post"
        a, b = match.span(group)
        if a <= left < right <= b or match.start() <= left < right <= match.end():
            return (("intersection", line[a:b], None), match.span(), match.span(), "junction_phrase")
    if not cross_reference or not re.fullmatch(PAIR, line[left:right], re.I):
        return None
    # A unique named pair in the same excerpt line can be the antecedent of
    # “the intersection”. An intervening second pair leaves the relation open.
    pairs = list(re.finditer(PAIR, line, re.I))
    heads = list(re.finditer(r"\bthe (intersection|corner)\b", line[right:], re.I))
    if len(pairs) == len(heads) == 1 and event[0] >= right:
        head = heads[0]
        witness = right + head.start(), right + head.end()
        return (("intersection", line[left:right], None), witness, site, "definite_junction")
    return None


def _bridge(lines, frame, line, _event, site, cross_reference):
    left, right = site
    tail = re.match(r"\s+bridge\b", line[right:], re.I)
    if tail:
        right += tail.end()
    target = line[left:right]
    if target.casefold().endswith(" bridge") and not re.match(rf"\s+{ROAD}\b", line[right:], re.I):
        return (("bridge", target, None), (left, right), (left, right), "bridge_name")
    if not cross_reference or frame["action"] != "CLOSE" or not CLOCK_ROW.match(line):
        return None
    previous = lines.get(frame["site_line"] - 1)
    if not previous:
        return None
    base, prior = previous
    if not CLOCK_ROW.match(prior) or len(list(BRIDGE_HEAD.finditer(prior))) != 1:
        return None
    pattern = rf"\b{re.escape(target.rstrip('.'))}\.?\s+bridge\b"
    match = re.search(pattern, prior, re.I)
    if match and re.search(r"\bclosed\b", prior[match.end():], re.I):
        return (("bridge", match[0], None), (left, right), tuple(base + n for n in match.span()), "parallel_bridge_row")
    return None


def _side(_lines, frame, line, _event, site, _cross_reference):
    left, right = site
    for match in SIDE.finditer(line):
        if match.start("site") == left and frame["scope"] == "area":
            access_prefix = line[:match.start()]
            if not re.search(rf"{ACCESS}\s*$", access_prefix, re.I):
                continue
            return (("area", line[left:right], norm_entity(match["road"]).replace(" ", "_")),
                    (match.start(), right), (match.start(), right), "named_side")
    return None


def refine_scope(lines, frame, baseline, *, method):
    """Compare lexical, governed, and governed-with-limited-reference arms."""
    event_line, site_line = frame["event_line"], frame["site_line"]
    if event_line != site_line or baseline["segment"] or baseline["scope"] not in {"road_segment", "area", "unknown"}:
        return baseline
    base, line = lines[site_line]
    event = tuple(n - base for n in baseline["anchors"]["event"])
    site = tuple(n - base for n in baseline["anchors"]["site"])
    can_reference = method in {"lexical", "limited_reference"}
    proposals = [proposal for detect in (_junction, _bridge, _side)
                 if (proposal := detect(lines, frame, line, event, site, can_reference))]
    if len(proposals) != 1:
        return baseline
    (scope, target, side), witness, support, rule = proposals[0]
    if method != "lexical" and not _governed(line, event, witness, baseline["action"]):
        return baseline
    if baseline["side"] and side and baseline["side"] != side:
        return baseline
    support_span = list(support) if rule == "parallel_bridge_row" else [base + n for n in support]
    return {
        **baseline, "scope": scope, "target": target, "side": side or baseline["side"],
        "anchors": {**baseline["anchors"], "spatial_attachment": {
            "span": [base + n for n in witness], "support_span": support_span, "rule": rule,
        }},
    }
