"""Evidence from the bounded October 2026 Harvard celebration page."""
from datetime import date

from harvard_notices import extract


CELEBRATION_ID = "E08"
CELEBRATION_URL = "https://1776.history.fas.harvard.edu/event/america-250-harvard-390-celebration?occ_id=0"
TITLE = "America 250 & Harvard 390 Celebration"
EVENT_DATE = date(2026, 10, 30)
ENTRY_GATES = frozenset({"Johnston", "Meyer", "Morgan (Widener)", "Solomon (Lamont)"})


def entry_only(claim):
    """The reviewed notice explicitly limits admission at specified gates."""
    return (claim.source == CELEBRATION_URL and claim.target == "yard" and claim.scope == "yard_entry"
            and claim.action == "LIMIT_ENTRY" and claim.precision == "minute" and claim.mode == "foot"
            and claim.permission == "harvard_id" and frozenset(claim.gates) == ENTRY_GATES
            and claim.start is not None and claim.start.date() == EVENT_DATE and claim.end is None)


def celebration_claims(plain, observed):
    """Read exactly the two separately scoped statements, preserving the open-ended entry notice."""
    if TITLE not in plain.splitlines():
        return ()
    claims = extract(plain, CELEBRATION_URL, observed_at=observed)
    entries = [claim for claim in claims if entry_only(claim)]
    theatres = [claim for claim in claims if claim.target == "theatre" and claim.action == "CLOSE"
                and claim.precision == "minute" and claim.mode == "foot" and claim.start is not None
                and claim.end is not None and claim.start.date() == EVENT_DATE and claim.end.date() == EVENT_DATE]
    if len(entries) != 1 or len(theatres) != 1:
        return ()
    return entries[0], theatres[0]


def celebration_history(plain, observed):
    claims = celebration_claims(plain, observed)
    if not claims:
        return None
    entry, theatre = claims
    return {"source": CELEBRATION_URL, "title": TITLE, "event_date": EVENT_DATE.isoformat(),
            "entry_start": entry.start.isoformat(), "entry_end": None, "entry_gates": entry.gates,
            "entry_profile": entry.permission, "theatre_start": theatre.start.isoformat(),
            "theatre_end": theatre.end.isoformat()}
