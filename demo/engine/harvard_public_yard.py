"""Read the public-access dates in Harvard Visit's seasonal Yard statement."""
from datetime import date
import re

from harvard_notices import NY


VISITOR_SOURCE_ID = "V01"
VISITOR_URL = "https://www.harvard.edu/visit/"
MONTHS = {name: index for index, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
    start=1)}
WORD_DATE = r"([A-Za-z]+) (\d{1,2})"
WINTER_PARAGRAPH = re.compile(
    r"The Harvard University Visitor Center is closed for winter recess from " + WORD_DATE + r" through " + WORD_DATE
    + r"\. During this time Harvard Yard remains open to the public\."
)


def parse_visit_period(plain):
    """Return month/day bounds from the scoped paragraph, with no inferred year."""
    paragraphs = [line for line in plain.splitlines() if "winter recess" in line.casefold() and
                  "visitor center" in line.casefold()]
    if len(paragraphs) != 1 or not (match := WINTER_PARAGRAPH.fullmatch(paragraphs[0])):
        return None
    try:
        first = date(2000, MONTHS[match[1]], int(match[2]))
        last = date(2000, MONTHS[match[3]], int(match[4]))
    except (KeyError, ValueError):
        return None
    return f"{first:%m-%d}/{last:%m-%d}"


def valid_visit_period(window):
    if window is None:
        return True
    if not isinstance(window, str) or not re.fullmatch(r"\d{2}-\d{2}/\d{2}-\d{2}", window):
        return False
    try:
        for part in window.split("/"):
            date.fromisoformat("2000-" + part)
    except ValueError:
        return False
    return True


def visitor_evidence(policy, known, latest, now, fresh_after):
    """Resolve today's public-window evidence separately from gate authorization."""
    check = {"source": VISITOR_URL, "status": "REVIEWED_DATES_ONLY"}
    if latest and latest["checked_at"] <= now:
        check.update(checked_at=latest["checked_at"].isoformat(), fetch_status=latest["status"])
    if not known or not (known["checked_at"] <= now and known["checked_at"].astimezone(NY).date() >= policy.observed):
        return check
    expected = f"{policy.public_from:%m-%d}/{policy.public_through:%m-%d}"
    statement = known["visit_public_window"]
    check.update(observed_at=known["checked_at"].isoformat(), published_period=statement, sha256=known["hash"])
    if statement != expected:
        check["status"] = "REVIEW_REQUIRED"
    elif (latest and latest["status"] == "FETCHED" and latest["checked_at"] == known["checked_at"]
          and known["checked_at"].timestamp() > fresh_after):
        check["status"] = "PUBLISHED_DATES_MATCH"
    return check
