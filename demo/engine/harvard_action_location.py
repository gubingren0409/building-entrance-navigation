"""Locate repeated place mentions by their role in one anchored access action."""
import re

from harvard_indexed_evidence import CLAUSE_BREAK, compile_frame, line_evidence
from harvard_scope_evidence import BEFORE_EVENT, EXCERPT_BREAK


NOTICE_BOUNDARY = re.compile(rf"{CLAUSE_BREAK.pattern}|\[(?:…|\.{3})\]|,\s+(?:but|whereas|while)\b", re.I)
NEIGHBOR = re.compile(
    r"\b(?:near|nearby|outside|by|at|on|along|around|under|beyond|toward|before|after|via|across from|"
    r"adjacent to|opposite|next to|and|including|between|from|to|formerly|previously)\s+(?:the\s+)?$", re.I,
)
FACILITY = re.compile(r"\b(?P<facility>sidewalk|crosswalk|bridge|entrance|gate|pedestrian access)\s+"
                      r"(?:on|at|along|of|across|through)\s+(?:the\s+)?$", re.I)
ACCESS = re.compile(r"\b(?:pedestrians?|foot traffic|pedestrian access|walkway access|vehicle access)\b", re.I)
POST_ACTION_ACCESS = re.compile(r"\s+(?:at|along|on|through|across)\s+(?:the\s+)?", re.I)
AUDIENCE = re.compile(r"\s+(?P<group>residents|visitors|pedestrians|drivers|cyclists)\s+", re.I)


def mention_spans(text, literal):
    if not literal:
        return []
    return [match.span() for match in re.finditer(rf"(?<![\w’'-]){re.escape(literal)}(?![\w’'-])", text)]


def clause_window(boundaries, left, right, size):
    start = max((b for a, b in boundaries if b <= left), default=0)
    end = min((a for a, b in boundaries if a >= right), default=size)
    return start, end


def witness_role(text, event, mention, bounds, action, scope):
    left, right = mention
    start, end = event
    prefix = text[bounds[0]:left]
    if right <= start:
        between = text[right:start]
        if CLAUSE_BREAK.search(between) or len(list(EXCERPT_BREAK.finditer(between))) > 1:
            return None
        between = EXCERPT_BREAK.sub(" ", between)
        audience = AUDIENCE.match(between) if action == "RECOMMEND_DETOUR" else None
        if audience and not NEIGHBOR.search(prefix) and BEFORE_EVENT.fullmatch(between[audience.end():]):
            return "detour_audience", audience["group"].casefold()
        facility = FACILITY.search(prefix)
        if BEFORE_EVENT.fullmatch(between):
            if facility and (scope == facility["facility"].casefold()
                             or scope == "door" and facility["facility"].casefold() == "entrance"):
                return "affected_facility", None
            if not NEIGHBOR.search(prefix) and not prefix.rstrip().endswith(("/", "&")):
                return "affected_subject", None
    elif action in {"CLOSE", "REOPEN", "RESTRICT", "NOT_AFFECTED"} and start < left:
        # A place immediately following access wording or a verified access
        # predicate can describe where that access changes.
        stop = min(end, left)
        through = text[bounds[0]:stop]
        gap = text[stop:left]
        if left < end:
            prep = re.search(r"\s+(?:at|along|on|through|across)\s+(?:the\s+)?$", through, re.I)
            through, gap = (through[:prep.start()], prep[0]) if prep else (through, "")
        if (ACCESS.search(through) and POST_ACTION_ACCESS.fullmatch(gap)
                and not NOTICE_BOUNDARY.search(text[start:left])):
            return "access_location", None
    return None


def select_mention(text, event, mentions, frame, policy):
    boundaries = [match.span() for match in NOTICE_BOUNDARY.finditer(text)]
    choices = []
    for mention in mentions:
        left, right = mention
        start, end = event
        bounds = clause_window(boundaries, min(left, start), max(right, end), len(text))
        role = witness_role(text, event, mention, bounds, frame["action"], frame["scope"])
        if policy == "proximity" or role:
            distance = max(start - right, left - end, 0)
            choices.append((distance, mention, bounds, role))
    if policy == "proximity" and choices:
        nearest = min(choice[0] for choice in choices)
        choices = [choice for choice in choices if choice[0] == nearest]
    if len(choices) != 1:
        return None
    _, mention, (first, last), role = choices[0]
    if sum(first <= a < b <= last for a, b in mentions) != 1:
        return None
    return mention, (first, last), role


def recover_frame(item, lines, tokens, frame, *, policy):
    """Recompile only rejected repeated-place frames using an original source window."""
    event_line, site_line = frame["event_line"], frame["site_line"]
    if event_line != site_line or site_line not in lines:
        return None, "site_and_action_not_on_same_line"
    base, text = lines[site_line]
    event_span = line_evidence(lines, event_line, frame["event_quote"])
    mentions = mention_spans(text, frame["site"].strip())
    if not event_span or len(mentions) < 2:
        return None, "no_unique_action_with_repeated_site"
    event = tuple(n - base for n in event_span)
    chosen = select_mention(text, event, mentions, frame, policy)
    if not chosen:
        return None, "no_unique_supported_location"
    mention, (first, last), role = chosen
    selected = [base + n for n in mention]
    local_lines = {site_line: (base + first, text[first:last])}
    local_tokens = {key: value for key, value in tokens.items()
                    if base + first <= value["span"][0] < value["span"][1] <= base + last}
    scoped_frame = frame
    if policy == "predicate" and role and role[0] == "detour_audience" and frame["permission"].casefold() == role[1]:
        scoped_frame = {**frame, "permission": "", "permission_quote": ""}
    compiled, reason = compile_frame(item, local_lines, local_tokens, scoped_frame)
    if compiled is None or compiled["anchors"]["site"] != selected:
        return None, reason or "site_span_disagrees_with_verified_window"
    compiled["anchors"]["action_location"] = {
        "site_span": selected, "action_span": event_span, "window_span": [base + first, base + last],
        "occurrences": len(mentions), "role": role[0] if role and policy == "predicate" else "proximity",
    }
    if role and role[0] == "detour_audience" and policy == "predicate":
        compiled["audience"] = role[1]
    return compiled, None
