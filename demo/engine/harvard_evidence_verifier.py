"""Validate candidate claim fields without using any reference labels.

Character anchors certify literal presence. Narrow field rules support review;
the verifier does not certify that quoted statements are physically true.
"""
from datetime import date, datetime, timedelta
import re
import unicodedata
from zoneinfo import ZoneInfo


NY = ZoneInfo("America/New_York")
ACTION_WORDS = {
    "CLOSE": r"\b(?:clos(?:e|ed|es|ing|ure|ures)|block(?:ed|age)|"
             r"prohibit(?:ed|s)?|restrict(?:ed|ion|ions|s)?|off-limits|unavailable|"
             r"no (?:through traffic|access|pedestrian access)|suspend(?:ed|s)?|"
             r"will be shut|will be interrupted)\b",
    "REOPEN": r"\b(?:re[- ]?open(?:ed|s|ing)?|restor(?:e|ed|es|ation|ing)|"
              r"resum(?:e|ed|es|ing)|lift(?:ed|s|ing)?|has opened|now open)\b",
    "LIMIT_ENTRY": r"\b(?:tickets?|required|only|limited|restrict(?:ed|ion|ions)?|check-in)\b",
    "EVACUATE": r"\b(?:evacuat(?:ed|e|ion|ing)|cleared the building)\b",
    "SERVICE_SHIFT": r"\b(?:virtual|remote|relocat(?:ed|ion|e)|moved|alternative)\b",
    "NOT_AFFECTED": r"\b(?:remain|remains|maintained|unaffected|unimpeded|will stay|will continue)\b",
    "RECOMMEND_DETOUR": r"\b(?:detour|detoured|reroute|rerouted|alternate|temporary walkway)\b",
}
MODE_WORDS = {
    "foot": r"\b(?:pedestria\w+|people walking|on foot|foot traffic|walkers)\b",
    "motor_vehicle": r"\b(?:vehicl\w+|motorists?|drivers?|motor traffic)\b",
    "bicycle": r"\b(?:bicycl\w+|cyclists?|people biking|bike traffic)\b",
}
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")
MONTH_TOKEN = "|".join(
    name + ("|" + name[:3] if len(name) > 3 else "") for name in MONTHS
) + "|sept"
MONTH_DAY = re.compile(
    rf"\b({MONTH_TOKEN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,\s*(\d{{4}}))?\b", re.I
)
ISO_DAY = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
SHARED_MONTH_RANGE = re.compile(
    rf"\b({MONTH_TOKEN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
    rf"\s*(?:[-–—]|and|through|to)\s*(\d{{1,2}})(?:st|nd|rd|th)?"
    rf"(?:\s*,\s*(\d{{4}}))?\b", re.I
)
CLOCK = re.compile(r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\.?(?!\w)", re.I)
CLOCK_RANGE = re.compile(
    r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(?:[-–—]|to)\s*"
    r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\.?(?!\w)", re.I
)
PHASE = {
    "announced": r"\b(?:will|shall|scheduled|planned|expected|tomorrow|starting|to be|anticipated|beginning)\b",
    "reported": r"\b(?:is|are|has|have|was|were|now|currently|reopened|occurred|remains|reopened|resumed)\b",
}
EVIDENCE_FIELDS = ("event_quote", "target_quote", "mode_quote", "direction_quote",
                   "start_quote", "end_quote", "permission_quote", "phase_quote", "geometry_quote")
EMPTY = {"unknown", "unspecified", "none", "null", ""}


def known(value):
    return value if isinstance(value, str) and value.strip().casefold() not in EMPTY else None


def norm_entity(value):
    """Normalize spelling, without dropping side, direction or relative bounds."""
    value = unicodedata.normalize("NFKC", value or "").casefold().replace("_", " ")
    value = re.sub(r"(?<!\w)mt\.?(?=\s)", "mount", value)
    value = re.sub(r"\bmass(?:achusetts)?\.?\s+av(?:enue|e)\.?(?=\s|$)",
                   "massachusetts avenue", value)
    value = re.sub(r"(?<=\w)\s+st\.?$", " street", value)
    value = re.sub(r"(?<=\w)\s+ave\.?$", " avenue", value)
    value = re.sub(r"(?<=\w)\s+rd\.?$", " road", value)
    value = re.sub(r"^\s*the\s+", "", value)
    return " ".join(re.findall(r"[^\W_]+", value))


def anchor(text, quote):
    if known(quote) is None:
        return None
    quote = quote.strip()
    i = text.find(quote)
    if i < 0 or text.find(quote, i+1) >= 0:
        return None
    return i, i+len(quote)


def mentions_day(quote, observed_day, proposed):
    if not quote:
        return False

    def match(month, day, year):
        return int(day) == proposed.day and month == proposed.month and (
            int(year) == proposed.year if year else observed_day is not None and observed_day.year == proposed.year
        )

    for v in ISO_DAY.finditer(quote):
        if (int(v[1]), int(v[2]), int(v[3])) == (proposed.year, proposed.month, proposed.day):
            return True
    for v in MONTH_DAY.finditer(quote):
        month = 1+next(i for i, name in enumerate(MONTHS) if name.startswith(v[1].lower()))
        if match(month, v[2], v[3]):
            return True
    for v in SHARED_MONTH_RANGE.finditer(quote):
        month = 1+next(i for i, name in enumerate(MONTHS) if name.startswith(v[1].lower()))
        if match(month, v[2], v[4]) or match(month, v[3], v[4]):
            return True
    return False


def times_in(quote):
    times = set()
    for m in CLOCK.finditer(quote):
        times.add((int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0), int(m[2] or 0)))
    for m in CLOCK_RANGE.finditer(quote):
        a, b = int(m[1]), int(m[3])
        # Only infer a shared meridiem when the resulting order is natural.
        if a % 12 * 60 + int(m[2] or 0) < b % 12 * 60 + int(m[4] or 0):
            times.add((a % 12 + (12 if m[5].lower() == "p" else 0), int(m[2] or 0)))
    return times


def valid_time(value, quote, published, *, end_kind=None):
    if not value or not quote:
        return None
    try:
        if len(value) == 10:
            day = date.fromisoformat(value)
            actual = day-timedelta(days=1) if end_kind == "after_inclusive_day" else day
            if not mentions_day(quote, published, actual):
                return None
            if end_kind == "after_inclusive_day" and not (
                re.search(r"\b(?:through|inclusive|until the end)\b", quote, re.I)
                or SHARED_MONTH_RANGE.search(quote)
            ):
                return None
            return day.isoformat()
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None or stamp.second or stamp.microsecond:
            return None
        wall = stamp.astimezone(NY)
        if (stamp.hour, stamp.minute, stamp.utcoffset()) != (wall.hour, wall.minute, wall.utcoffset()):
            return None
        if not mentions_day(quote, published, wall.date()) or (wall.hour,wall.minute) not in times_in(quote):
            return None
        return wall.isoformat()
    except (ValueError, OverflowError):
        return None


def candidate_bundle(frozen_item, candidates, *, gate=True):
    """Normalize one notice and optionally qualify each requested field."""
    source = frozen_item["text"]
    pub = frozen_item.get("published_on")
    try:
        published = date.fromisoformat(pub) if pub else None
    except ValueError:
        published = None
    output = []
    rejected = []
    for candidate in candidates:
        value = dict(candidate)
        anchors = {k: anchor(source, value.get(k)) for k in EVIDENCE_FIELDS}
        event = value.get("event_quote") or ""
        obj = value.get("target_quote") or ""
        target = norm_entity(value.get("target"))
        action = value.get("action")
        if not anchors["event_quote"] or not target or action not in ACTION_WORDS:
            rejected.append({"candidate": value, "reason": "event_without_unique_literal_anchor_or_identity"})
            continue
        if gate and (
            not anchors["target_quote"] or target not in norm_entity(obj)
            or not re.search(ACTION_WORDS[action], event, re.I)
            or re.search(r"\b(?:no|not) (?:currently |be )?(?:closed|closing|reopened)\b", event, re.I)
        ):
            rejected.append({"candidate": value, "reason": "action_or_named_target_not_supported"})
            continue
        if gate:
            a0,a1=anchors["event_quote"]
            b0,b1=anchors["target_quote"]
            lo,hi=min(a0,b0),max(a1,b1)
            if hi-lo>420 or "\n\n" in source[min(a1,b1):max(a0,b0)]:
                rejected.append({"candidate":value,"reason":"action_and_target_lack_local_join"})
                continue
        mode = sorted(set(value.get("mode") or []))
        direction, side = known(value.get("direction")), known(value.get("side"))
        mode_detail = known(value.get("mode_detail"))
        scope = value.get("scope")
        phase = known(value.get("phase"))
        permission = known(value.get("permission"))
        segment = value.get("segment") or []
        start, end = known(value.get("start")), known(value.get("end"))
        notes = []
        if gate:
            mode_evidence = value.get("mode_quote") if anchors["mode_quote"] else ""
            direction_evidence = value.get("direction_quote") if anchors["direction_quote"] else ""
            geometry = value.get("geometry_quote") if anchors["geometry_quote"] else ""
            if mode_evidence and (anchors["mode_quote"][1]<anchors["event_quote"][0]-100
                                  or anchors["mode_quote"][0]>anchors["event_quote"][1]+100):
                mode_evidence = ""
            if re.search(r"\ball through traffic\b", event+" "+mode_evidence, re.I):
                mode_detail = "all_through_traffic_unenumerated"
                direction = "through"
            def mode_supported(name):
                regex = MODE_WORDS.get(name)
                return bool(regex and re.search(regex, mode_evidence, re.I))
            retained = [item for item in mode if mode_supported(item)]
            if retained != mode:
                notes.append("explicit_mode_not_supported")
            mode = retained
            direction_patterns = {
                "both": r"\b(?:both directions|two-way)\b",
                "entry": r"\b(?:entry|entrance|entering|access into|admission)\b",
                "exit": r"\b(?:exit|leaving|egress)\b",
                "through": r"\bthrough (?:traffic|travel|movement|access)\b",
                "northbound": r"\bnorthbound\b", "southbound": r"\bsouthbound\b",
                "eastbound": r"\beastbound\b", "westbound": r"\bwestbound\b",
            }
            if direction and (
                direction not in direction_patterns
                or not re.search(direction_patterns[direction], direction_evidence+" "+event, re.I)
            ):
                direction = None
                notes.append("direction_not_explicit")
            normalized_geo = norm_entity(geometry)
            if side and not re.search(r"\b"+re.escape(side)+r"\s+(?:side|sidewalk|footway|walkway)\b",
                                     normalized_geo, re.I):
                side = None
                notes.append("side_not_explicit")
            if segment and (len(segment) != 2 or not all(norm_entity(s) in normalized_geo for s in segment)):
                segment = []
                notes.append("bound_endpoints_not_supported")
            if phase and (phase not in PHASE or not re.search(
                PHASE[phase], value.get("phase_quote") or event, re.I
            )):
                phase = None
                notes.append("phase_not_supported")
            if permission and (
                not anchors["permission_quote"]
                or not re.search(r"\b(?:ticket|tickets|(?:harvard )?id|credential|permit|badge|pass)\b",
                                 value.get("permission_quote") or "", re.I)
            ):
                permission = None
                notes.append("permission_not_supported")
            if start:
                start = valid_time(start, value.get("start_quote") if anchors["start_quote"] else None, published)
                if start is None:
                    notes.append("start_not_supported")
            if end:
                end = valid_time(end, value.get("end_quote") if anchors["end_quote"] else None, published,
                                 end_kind=known(value.get("end_kind")))
                if end is None:
                    notes.append("end_not_supported")
            if start and end and start >= end:
                end = None
                notes.append("non_positive_interval")
        depth = lambda item: "minute" if item and "T" in item else ("day" if item else "unknown")
        granularity = depth(start or end)
        if start and end and depth(start)!=depth(end):
            granularity = f"start_{depth(start)}_end_{depth(end)}"
        output.append({
            "action":action,"target":target.replace(" ","_"),"scope":scope,
            "mode":mode,"mode_detail":mode_detail,"direction":direction,"side":side,
            "segment":[norm_entity(s) for s in segment],"phase":phase,
            "permission":permission,"start":start,"end":end,"precision":granularity,
            "approximate":bool(value.get("approximate")),
            "evidence_start":anchors["event_quote"][0],"evidence_end":anchors["event_quote"][1],
            "anchors":anchors,"uncertainty":notes,"usable_as_live_update":False,
        })
    return output,rejected
