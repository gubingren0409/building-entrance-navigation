"""Read dated opening headings without treating construction dates as meeting dates."""
from datetime import date
import re

from harvard_notices import MONTHS, first_date


FULL_DATE = rf"({'|'.join(MONTHS)})\s+(\d{{1,2}}),\s+(20\d{{2}})"
INLINE = re.compile(rf"CONSTRUCTION MEETING DATE\s*:\s*{FULL_DATE}", re.I)
DATE_LINE = re.compile(rf"DATE\s*:\s*{FULL_DATE}", re.I)
SECTION = re.compile(r"(?:CITY PROJECTS|UNIVERSITY PROJECTS|ANNOUNCEMENTS)\s*:?$", re.I)
ADDITIONAL_DATE = re.compile(r"(?:CONSTRUCTION MEETING )?DATE\s*:", re.I)


def verified_published_date(header, *, inline=False, expected=None):
    if "CONSTRUCTION MEETING MINUTES" in " ".join(header.upper().split()):
        match = re.search(r"\bDATE\s*:\s*([^\n]+)", header, re.I)
        return first_date(match[1]) if match else None

    opening = []
    for raw in header.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if SECTION.fullmatch(line) or len(opening) == 3:
            break
        opening.append(line)
    lines = [line for line in opening if ADDITIONAL_DATE.match(line)]
    if len(lines) != 1:
        return None

    match = INLINE.fullmatch(opening[0]) if inline else None
    if not match and expected is not None:
        match = DATE_LINE.fullmatch(lines[0])
    if not match:
        return None
    try:
        observed = date(int(match[3]), MONTHS[match[1].lower()], int(match[2]))
    except ValueError:
        return None
    return observed if expected is None or observed == expected else None
