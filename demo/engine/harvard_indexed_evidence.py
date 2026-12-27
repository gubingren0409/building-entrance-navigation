"""Compile closure frames from indexed source evidence, without map authority."""
from datetime import date, datetime, time, timedelta
import re

from harvard_evidence_verifier import (
    ACTION_WORDS, CLOCK, CLOCK_RANGE, ISO_DAY, MODE_WORDS, MONTH_DAY, MONTHS,
    PHASE, SHARED_MONTH_RANGE, known, norm_entity,
)
from harvard_temporal_diagnostic import NUMERIC, date_context, local_time


NEGATED_ACTION = re.compile(r"\b(?:not|never)\s+(?:be\s+)?(?:closed?|open(?:ed)?|reopen(?:ed)?)\b",re.I)
CONDITIONAL = re.compile(r"\b(?:if|unless|rain date|weather permitting|subject to change)\b",re.I)
THROUGH_TRAFFIC = re.compile(r"\ball (?:through|thru) traffic\b",re.I)
VENUE_ACCESS = {"building","library_locations","library_service_room","service","door"}
DIRECTIONS = {
    "entry": r"\b(?:entrance|entry|enter(?:ing)?|admission)\b",
    "exit": r"\b(?:exit|egress|leaving)\b",
    "both": r"\b(?:both directions|two-way)\b",
    "through": r"\b(?:through|thru)\s+(?:traffic|vehicles?|access)\b",
    **{d:d for d in ("northbound","southbound","eastbound","westbound")},
}
TOKEN_FIELDS = ("start_date","start_clock","end_date","end_clock")
MAX_LINE_SPAN = 3
CLAUSE_BREAK = re.compile(r";|[!?](?=\s+[A-Z])|(?<![aApP]\.m)(?<!\bSt)(?<!\bAve)(?<!\bRd)\.(?=\s+[A-Z])")
DISTRACTOR_LINE = re.compile(r"^\s*(?:festival|concert|party|performance|event|visiting)\s+(?:hours?|times?)\s*:",re.I)


def numbered_lines(text):
    return {number: (m.start(),m[0]) for number,m in enumerate(re.finditer(r"[^\n]+",text),1)}


def month_number(word):
    term = word.casefold()
    return next(i for i,m in enumerate(MONTHS,1) if m.startswith(term))


def temporal_tokens(item, lines):
    context, context_basis = date_context(item)
    year = context.year if context else None
    tokens = {}
    for line,(base,text) in lines.items():
        found = []

        def add(match, kind, value, basis, *, span=None):
            left,right = span or match.span()
            found.append((left,right,kind,value.isoformat(),basis))

        def day(match, y, m, d, *, span=None):
            if y is None:
                return
            try:
                add(match,"date",date(int(y),int(m),int(d)),
                    "explicit_or_same_year_context",span=span)
            except ValueError:
                pass

        combined_dates = []
        for match in SHARED_MONTH_RANGE.finditer(text):
            first,last = match.span(2),match.span(3)
            month = month_number(match[1])
            day(match,match[4] or year,month,match[2],span=(match.start(),first[1]))
            day(match,match[4] or year,month,match[3],span=(last[0],match.end()))
            combined_dates.append(match.span())
        for match in MONTH_DAY.finditer(text):
            if not any(left <= match.start() < right for left,right in combined_dates):
                day(match,match[3] or year,month_number(match[1]),match[2])
        for match in ISO_DAY.finditer(text):
            day(match,*match.groups())
        for match in NUMERIC.finditer(text):
            day(match,match[3] or year,match[1],match[2])
        if context_basis == "published_date":
            for match in re.finditer(r"\b(?:today|tomorrow|yesterday)\b",text,re.I):
                days = {"today":0,"tomorrow":1,"yesterday":-1}[match[0].lower()]
                add(match,"date",context+timedelta(days=days),"relative_to_publication")

        def clock(match, hour, minute, half, basis, span=None):
            hour,minute = int(hour),int(minute or 0)
            if not (1 <= hour <= 12 and 0 <= minute < 60):
                return
            value = time(hour%12 + (12 if half.lower()=="p" else 0),minute)
            add(match,"clock",value,basis,span=span)

        for match in CLOCK.finditer(text):
            clock(match,*match.groups(),"explicit_clock")
        for match in CLOCK_RANGE.finditer(text):
            left = int(match[1])%12*60+int(match[2] or 0)
            right = int(match[3])%12*60+int(match[4] or 0)
            if left < right:
                clock(match,match[1],match[2],match[5],"shared_meridiem",
                      (match.start(),match.end(2) if match[2] else match.end(1)))
        for match in re.finditer(r"\bnoon\b",text,re.I):
            add(match,"clock",time(12),"explicit_noon")

        for left,right,kind,value,basis in sorted(set(found)):
            token = f"T{len(tokens)+1}"
            tokens[token] = {"line":line,"kind":kind,"value":value,"text":text[left:right],
                             "span":[base+left,base+right],"basis":basis}
    return tokens


def line_evidence(lines, number, literal):
    if number not in lines or not known(literal):
        return None
    base,text = lines[number]
    literal = literal.strip()
    start = text.find(literal)
    if start < 0 or text.find(literal,start+1) != -1:
        return None
    return [base+start,base+start+len(literal)]


def directional_time(item, value, clock):
    if value is None:
        return None
    raw = value.isoformat() + ("T" + clock if clock else "")
    return local_time(raw,item)


def clause_attached(lines,event_line,event_span,row):
    base,text = lines[row["line"]]
    if DISTRACTOR_LINE.search(text):
        return False
    if row["line"] != event_line:
        # A listed date or street row can provide another line's hours.
        # The indexed frame decides the relation; exclude clearly different
        # named event-hours headings and excessive gaps in the compiler.
        return True
    a,b = sorted((event_span[0]-base,row["span"][0]-base))
    return CLAUSE_BREAK.search(text[a:b]) is None


def compile_frame(item, lines, tokens, frame):
    event_line,site_line = frame["event_line"],frame["site_line"]
    action,scope = frame["action"],frame["scope"]
    event,site = frame["event_quote"],frame["site"]
    a = line_evidence(lines,event_line,event)
    b = line_evidence(lines,site_line,site)
    if (not a or not b or not norm_entity(site) or abs(event_line-site_line)>MAX_LINE_SPAN
            or not re.search(ACTION_WORDS[action],event,re.I) or NEGATED_ACTION.search(event)):
        return None,"unbound_object_or_action"
    anchors = {"event":a,"site":b}
    warnings = []
    mode_quote = frame["mode_quote"]
    local_mode_anchor = line_evidence(lines,frame["mode_line"],mode_quote) if (
        abs(frame["mode_line"]-event_line) <= 1) else None
    if local_mode_anchor and not clause_attached(lines,event_line,a,
            {"line":frame["mode_line"],"span":local_mode_anchor}):
        local_mode_anchor = None
    mode = sorted({name for name in frame["mode"]
                   if local_mode_anchor and re.search(MODE_WORDS[name],mode_quote,re.I)})
    if local_mode_anchor:
        anchors["mode"] = local_mode_anchor
    if set(mode) != set(frame["mode"]):
        warnings.append("unsupported_mode_omitted")
    if not mode and scope in {"sidewalk","crosswalk"} and re.search(r"\b(?:sidewalk|crosswalk|pedestrian crossing)",site+" "+event,re.I):
        mode,mode_basis = ["foot"],"facility_derived"
    else:
        mode_basis = "explicit" if mode else "unknown"

    bounds_line = frame["bounds_line"]
    bounds = frame["bounds"]
    spans = [line_evidence(lines,bounds_line,name) for name in bounds] if abs(bounds_line-site_line)<=1 else []
    if len(bounds) != 2 or len(spans) != 2 or not all(spans) or spans[0] == spans[1]:
        if bounds:
            warnings.append("unsupported_bounds_omitted")
        bounds = []
    else:
        anchors["bounds"] = spans
    context = " ".join(lines[n][1] for n in sorted({event_line,site_line}))
    side = known(frame["side"])
    if side and not re.search(rf"\b{side}(?:ern)?\s+(?:side|sidewalk|footway|walkway)",context,re.I):
        side = None
    direction = known(frame["direction"])
    if direction and not re.search(DIRECTIONS[direction],context,re.I):
        direction = None
    phase = known(frame["phase"])
    if CONDITIONAL.search(event):
        phase = "tentative"
    elif phase in PHASE and not re.search(PHASE[phase],event,re.I):
        # Headline/list framing can state schedule without a finite verb.
        if not (phase == "announced" and action == "CLOSE" and re.search(r"\bclosures?\b",event,re.I)):
            phase = None
    mode_detail = None
    if not mode and THROUGH_TRAFFIC.search(event):
        direction,mode_detail = "through","all_through_traffic_unenumerated"
    elif not mode and scope == "road_segment" and action == "CLOSE":
        mode_detail = "road_closure_unenumerated"
    elif not mode and scope in VENUE_ACCESS and frame["venue_scope_detail"]:
        mode_detail = "venue_access_no_transport_mode_named"
    permission = known(frame["permission"])
    if permission:
        permitted = line_evidence(lines,event_line,frame["permission_quote"])
        if not permitted or not re.search(r"\b(?:ticket|credential|ID|public|students|staff|residents|permit|faculty)",frame["permission_quote"],re.I):
            permission = None
        else:
            anchors["permission"] = permitted

    selected = {}
    for field in TOKEN_FIELDS:
        key = frame[field]
        if not key:
            continue
        row = tokens.get(key)
        kind = "date" if field.endswith("_date") else "clock"
        if (not row or row["kind"] != kind or abs(row["line"]-event_line)>MAX_LINE_SPAN
                or kind=="clock" and not clause_attached(lines,event_line,a,row)):
            warnings.append("invalid_"+field)
            continue
        selected[field] = row["value"]
        anchors[field] = {"id":key,"span":row["span"],"line":row["line"],"basis":row["basis"]}
    left = date.fromisoformat(selected["start_date"]) if "start_date" in selected else None
    right = date.fromisoformat(selected["end_date"]) if "end_date" in selected else None
    start_clock,end_clock = selected.get("start_clock"),selected.get("end_clock")
    if not right and end_clock and not frame["end_date"]:
        right = left
    if frame["end_relation"] == "inclusive_day":
        heading = " ".join(lines[n][1] for n in sorted({v["line"] for k,v in anchors.items()
                          if k in {"start_date","end_date"}}))
        if right and left and right >= left and not (start_clock or end_clock) and re.search(r"\b(?:through|inclusive)\b",event+" "+heading,re.I):
            right += timedelta(days=1)
        else:
            right = None
            warnings.append("unproven_inclusive_interval")
    if right is not None and right == left and start_clock and end_clock and end_clock <= start_clock:
        if (frame["end_relation"]=="following_morning"
                and (re.search(r"\b(?:overnight|next day|following morning|next morning)\b",context,re.I)
                     or start_clock.startswith(("18","19","20","21","22","23"))
                     and end_clock.startswith(("00","01","02","03","04","05","06","07","08")))):
            right += timedelta(days=1)
        else:
            right = None
            warnings.append("ambiguous_overnight_end")
    start,end = directional_time(item,left,start_clock),directional_time(item,right,end_clock)
    if start and end and start.isoformat() >= end.isoformat():
        end = None
        warnings.append("non_positive_interval")
    precision = "minute" if isinstance(start,datetime) or isinstance(end,datetime) else (
        "day" if start or end else "unknown")
    if not start and not end and frame["relative_precision"] == "approximate_duration" and re.search(
        r"\b(?:about|approximately|roughly)\b.{0,24}\b(?:hours?|days?|weeks?)\b",context,re.I):
        precision = "approximate_duration"
    if not start and not end and frame["relative_precision"] == "recurring_time_context" and re.search(
        r"\b(?:every|each|Sundays|Mondays|Tuesdays|Wednesdays|Thursdays|Fridays|Saturdays)\b",context,re.I):
        precision = "recurring_time_context"
    return {
        "action":action,"target":site,"scope":scope,"side":side,"segment":bounds,
        "mode":mode,"mode_basis":mode_basis,"phase":phase,"mode_detail":mode_detail,
        "direction":direction,"permission":permission,"precision":precision,
        "start":start.isoformat() if start else None,"end":end.isoformat() if end else None,
        "approximate":bool(frame["approximate"] and re.search(r"\b(?:about|around|approximate\w*|roughly|expected)\b",context,re.I)),
        "anchors":anchors,"uncertainty":warnings,"map_status":"not_checked","usable_as_live_update":False,
    },None
