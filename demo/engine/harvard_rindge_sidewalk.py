"""Extract scoped Rindge Avenue access statements without granting live access."""

from datetime import date, timedelta
from hashlib import sha256
import re

from harvard_notices import MONTHS, first_date
from harvard_sources import PageText


RINDGE = r"Rindge(?:\s+Ave\.?)?"
PARKWAY = r"Alewife\s+Brook\s+(?:Parkway|PKWY|PWKY)"
ADDRESS = rf"341\s+{RINDGE}"
NORTH = r"(?:North(?:ern)?\s+sidewalk|sidewalk\s+(?:on\s+(?:the\s+)?)?North\s+side)"
NORTH_KEY = "rindge_ave_north_sidewalk"
PROJECT = re.compile(r"IQHQ\s*\(\s*JERRY(?:['’]|\ufffd{1,2})S POND\s*\)", re.I)
WEEKDAY = r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
CLOSURES = (
    (re.compile(rf"^{RINDGE}\s+{NORTH}\s+closed\s+from\s+{PARKWAY}\s+to\s+{ADDRESS}(?=\s|\.|$)", re.I), True),
    (re.compile(rf"^{RINDGE}\s*\(\s*{ADDRESS}\s*[-–—]\s*{PARKWAY}\s*\)\s*[-–—]\s*{NORTH}\s+closed\b", re.I), True),
    (re.compile(rf"^{RINDGE}\s*\(\s*{NORTH}\s+Alewife\s*[-–—]\s*{ADDRESS}\s*\)\s*[-–—]\s*closed\b", re.I), False),
)
CITY_REOPEN = re.compile(
    rf"\bSidewalk\s+to\s+reopen\s+(?P<weekday>{WEEKDAY})\s+(?P<month>\d{{1,2}})/(?P<day>\d{{1,2}})\b", re.I
)
DEVELOPER_REOPEN = re.compile(
    rf"^{NORTH}\s+of\s+{RINDGE}\s+to\s+open\s+(?P<weekday>{WEEKDAY})\s+"
    rf"(?P<month>{'|'.join(MONTHS)})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b", re.I
)
DEVELOPER_CLOSED = re.compile(rf"^{NORTH}\s+of\s+{RINDGE}\s+to\s+remain\s+closed\b", re.I)
DEVELOPER_DIVERT = re.compile(rf"\bpedestrian detour\s+to\s+sidewalk\s+South\s+of\s+{RINDGE}(?=[.\s]|$)", re.I)
LINEAR_TRANSPORT = re.compile(r"^Traffic Update:\s*Linear Pathway from MBTA Bus turnaround\b.*\bRussel+l? Field\b", re.I)
LINEAR_OPEN = re.compile(r"\bLinear Path\s+will\s+remain\s+open\s+to\s+(?:the\s+)?public\s+without\s+obstruction\b", re.I)
WEEK = re.compile(rf"Week of ({'|'.join(MONTHS)}) (\d{{1,2}})(?:st|nd|rd|th)?, (20\d{{2}}):", re.I)
CONDITIONAL = re.compile(r"^\s*,?\s*(?:if|unless|pending)\b", re.I)
NOT_A_FOOT_CLOSURE = re.compile(r"^\s*(?:only\s+)?(?:to|for)\s+(?:motor|delivery|construction|vehicular|bicycl)\w*\b", re.I)


def planned_date(match, week):
    try:
        month = match["month"]
        month = int(month) if month.isdecimal() else MONTHS[month.casefold()]
        years = [week.year, (week + timedelta(days=6)).year]
        dates = [date(year, month, int(match["day"])) for year in sorted(set(years))]
    except (KeyError, ValueError):
        return None
    return next((value for value in dates if week <= value <= week + timedelta(days=6)
                 and value.strftime("%A").casefold() == match["weekday"].casefold()), None)


def statement(target, action, clause, *, phase, scheduled=None, endpoints=None):
    return {"target": target, "action": action, "mode": "foot", "phase": phase,
            "evidence_sha256": sha256(clause.encode()).hexdigest(),
            "scheduled_date": scheduled.isoformat() if scheduled else None, "endpoints": endpoints,
            "field_state": "UNKNOWN", "activation": None, "clears_previous_restrictions": False}


def city_statements(lines, meeting):
    # Only match the sidewalk named at the start of a work-details line. Material
    # deliveries can mention the same street without restricting pedestrian access.
    for i, line in enumerate(lines):
        clause = " ".join(lines[i:i + 2])
        for pattern, full_name in CLOSURES:
            match = pattern.match(clause)
            if not match or NOT_A_FOOT_CLOSURE.match(clause[match.end():]):
                continue
            endpoints = ["Alewife Brook Parkway" if full_name else "Alewife (abbreviated)", "341 Rindge Avenue"]
            reports = [statement(NORTH_KEY, "CLOSE", match[0], phase="reported_in_minutes", endpoints=endpoints)]
            suffix = clause[match.end():].lstrip(". ")
            if (opening := CITY_REOPEN.match(suffix)) and (scheduled := planned_date(opening, meeting)):
                phase = "conditional" if CONDITIONAL.match(suffix[opening.end():]) else "announced"
                reports.append(statement(NORTH_KEY, "REOPEN", opening[0], phase=phase, scheduled=scheduled,
                                         endpoints=endpoints))
            return reports
    return []


def city_project_row(raw, expected_meeting):
    import pymupdf

    with pymupdf.open(stream=raw, filetype="pdf") as report:
        first = report[0].get_text()
        heading = re.search(r"\bDATE[ \t]*:[ \t]*([^\n]+)", first, re.I)
        if (not heading or first_date(heading[1]) != expected_meeting
                or "CONSTRUCTION MEETING MINUTES" not in " ".join(first.upper().split())):
            raise ValueError("Dated Cambridge construction minutes header did not match")
        matches = []
        for page in report:
            if not PROJECT.search(page.get_text()):
                continue
            for table in page.find_tables().tables:
                for cells in table.extract():
                    if len(cells) != 2 or not all(cells):
                        continue
                    label, work = cells
                    headers = [" ".join(line.split()) for line in label.splitlines() if line.strip()]
                    if not headers or not PROJECT.fullmatch(headers[0]):
                        continue
                    if not any(re.fullmatch(r"CONTRACTOR:\s*SUMCO", line, re.I) for line in headers):
                        raise ValueError("The Jerry’s Pond row contractor did not match")
                    lines = [" ".join(line.split()) for line in work.splitlines() if line.strip()]
                    matches.append((page.number + 1, lines))
    if len(matches) != 1:
        raise ValueError("The dated report did not identify one Jerry’s Pond project row")
    return matches[0]


def developer_weeks(html):
    page = PageText()
    page.feed(html)
    weeks = {}
    week = None
    for line in page.text().splitlines():
        if match := WEEK.fullmatch(line):
            week = date(int(match[3]), MONTHS[match[1].casefold()], int(match[2]))
            if week in weeks:
                raise ValueError("Duplicate project update week")
            weeks[week] = []
        elif week and line.casefold().startswith("traffic update:"):
            weeks[week].append(line)
    return weeks


def developer_statements(lines, week):
    reports = []
    for line in lines:
        if not LINEAR_TRANSPORT.match(line):
            continue
        if match := LINEAR_OPEN.search(line):
            reports.append(statement("mbta_turnaround_to_russell_field_path", "KEEP_OPEN", match[0], phase="announced"))
        for clause in (part.strip() for part in line.split(";")[1:]):
            if found := DEVELOPER_CLOSED.match(clause):
                reports.append(statement(NORTH_KEY, "CLOSE", found[0], phase="announced"))
            if (opening := DEVELOPER_REOPEN.match(clause)) and (scheduled := planned_date(opening, week)):
                phase = "conditional" if CONDITIONAL.match(clause[opening.end():]) else "announced"
                reports.append(statement(NORTH_KEY, "REOPEN", opening[0], phase=phase, scheduled=scheduled))
            if detour := DEVELOPER_DIVERT.search(clause):
                reports.append(statement("rindge_ave_south_sidewalk", "DIVERT", detour[0], phase="announced"))
    return reports
