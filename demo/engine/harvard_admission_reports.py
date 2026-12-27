"""Extract advisory admission reports without granting access at a gate."""
from datetime import date, timedelta
import re

from harvard_notices import MONTHS


YARD = r"(?:harvard\s+yard|the\s+yard)"
TARGET = rf"(?:access\s+to\s+)?{YARD}"
PUBLIC = r"(?:the\s+(?:general\s+)?public|members\s+of\s+the\s+public|visitors|tourists)"
EXCLUDED = r"(?:non[-\s]+harvard(?:[-\s]+(?:id|affiliat\w*))?(?:\s+holders)?|non[-\s]+affiliat\w*)"
CREDENTIAL = r"(?:(?:harvard\s+)?affiliates|(?:harvard[-\s]+)?id\s+holders|harvard\s+students(?:,?\s+faculty(?:\s+and\s+staff)?)?)"
STATE_VERB = r"(?:is|was|has\s+been|will\s+be)"
ACTOR = r"(?:the\s+university|harvard(?:\s+university)?)"
ADMISSION_LIMIT = (rf"(?:closed\s+to\s+(?:{PUBLIC}|{EXCLUDED})"
                   rf"|(?:restricted|limited)\s+to\s+{CREDENTIAL})")
STARTED = re.compile(
    rf"\b(?:{TARGET}\s+{STATE_VERB}\s+{ADMISSION_LIMIT}"
    rf"|{ACTOR}\s+(?P<action>(?:will\s+)?restrict(?:ed|s)?)\s+(?:access\s+to\s+{YARD}|{YARD}\s+access))\b", re.I,
)
EXTENDED = re.compile(
    rf"\b{TARGET}\s+(?:will\s+remain|remain(?:s|ed))\s+{ADMISSION_LIMIT}\s+"
    rf"(?:until\s+further\s+notice|indefinitely)\b", re.I,
)
RESTORED = re.compile(
    rf"\b(?:{YARD}\s+(?:(?:was|has(?:\s+been)?)\s+re-?opened|re-?opened|will\s+re-?open)\s+to\s+{PUBLIC}"
    rf"|access\s+to\s+{YARD}\s+(?:is|was)\s+no\s+longer\s+restricted)\b", re.I,
)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WEEKDAY = "|".join(WEEKDAYS)
MONTH = "|".join(MONTHS)
DAY = rf"(?:{WEEKDAY}|(?:{MONTH})\s+\d{{1,2}}(?:,\s+\d{{4}})?)"
TIME = re.compile(rf"^\s*on\s+(?P<date>{DAY})\b", re.I)
END = re.compile(rf"\buntil\s+(?P<date>{DAY})(?:\s+(?:morning|afternoon|evening))?\b", re.I)
UNSPECIFIED = re.compile(r"^\s*(?:to\s+" + CREDENTIAL + r"\s+)?(?:until\s+further\s+notice|indefinitely)\b", re.I)
CLAUSES = re.compile(r"[^\n;]+?(?=\n|;|(?<=[.!?])\s|$)")
SCOPE_BREAK = re.compile(r",\s+(?!\d{4}\b)|\b(?:though|although|since|except|while|however)\b", re.I)
HYPOTHETICAL = re.compile(
    r"\b(?:if|whether|unless|could|would|may|might|propos\w+|plans?\s+to|denied\s+that|rumou?rs?\s+that)\b", re.I,
)
PUBLIC_SCOPE = re.compile(ADMISSION_LIMIT, re.I)
AFFILIATE_COMPLEMENT = re.compile(rf"^\s+to\s+{CREDENTIAL}\b", re.I)


def local_day(label, publication, *, direction):
    """Derive a day only from an explicit date or a nearby weekday anchor."""
    label = label.lower()
    if label in WEEKDAYS:
        if publication is None:
            return None
        day = WEEKDAYS.index(label)
        if direction == "forward":
            return (publication + timedelta(days=(day - publication.weekday()) % 7)).isoformat()
        return (publication - timedelta(days=(publication.weekday() - day) % 7)).isoformat()
    parts = label.replace(",", "").split()
    if len(parts) < 3 and publication is None:
        return None
    if len(parts) == 2:
        # A month and day without a year may be retrospective across New Year.
        if abs(MONTHS[parts[0]] - publication.month) > 1:
            return None
        parts.append(str(publication.year))
    try:
        return date(int(parts[2]), MONTHS[parts[0]], int(parts[1])).isoformat()
    except ValueError:
        return None


def candidate(text, *, published_on=None):
    """Return clause-level reports. Dates are day-level and none authorize gates."""
    if not re.search(r"\bharvard\s+yard\b", text, re.I):
        return []
    explicit_public_scope = PUBLIC_SCOPE.search(text)
    reports = []
    for region in CLAUSES.finditer(text):
        clause = region[0]
        for kind, pattern in (("EXTEND_RESTRICTION", EXTENDED), ("REOPEN", RESTORED), ("LIMIT_ENTRY", STARTED)):
            for match in pattern.finditer(clause):
                prefix = clause[:match.start()]
                if HYPOTHETICAL.search(prefix.rsplit(",", 1)[-1]):
                    continue
                tail = SCOPE_BREAK.split(clause[match.end():], maxsplit=1)[0]
                if re.match(r"\s*(?:to|for)\s+(?:the\s+)?(?:media|press|reporters|vehicles|cars|bicycles|staff)\b", tail, re.I):
                    continue
                if (kind == "LIMIT_ENTRY" and match["action"] and not AFFILIATE_COMPLEMENT.match(tail)
                        and not (explicit_public_scope and END.match(tail.strip()))):
                    continue
                event = "EXTEND_RESTRICTION" if kind == "LIMIT_ENTRY" and UNSPECIFIED.match(tail) else kind
                lexical = match[0].lower()
                phase = "planned" if re.search(r"\bwill\b", lexical) else "reported"
                anchor = TIME.match(tail)
                day = local_day(anchor["date"], published_on,
                                direction="forward" if phase == "planned" else "backward") if anchor else None
                ending = END.search(tail) if kind == "LIMIT_ENTRY" and event != "EXTEND_RESTRICTION" else None
                planned_end = local_day(ending["date"], published_on, direction="forward") if ending else None
                span_end = match.end() + max(anchor.end() if anchor else 0, ending.end() if ending else 0)
                if event == "EXTEND_RESTRICTION" and kind == "LIMIT_ENTRY":
                    span_end = match.end() + UNSPECIFIED.match(tail).end()
                reports.append({"target": "harvard_yard", "scope": "public_admission", "action": event, "phase": phase,
                                "event_day": day, "planned_end_day": planned_end,
                                "end_is_indefinite": event == "EXTEND_RESTRICTION",
                                "named_public_gates": [], "usable_as_live_update": False,
                                "span": [region.start() + match.start(), region.start() + span_end]})
    return reports
