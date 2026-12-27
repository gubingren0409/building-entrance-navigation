"""Review the published visitor conditions for the Woodberry Poetry Room."""

from hashlib import sha256

from harvard_sources import PageText


WOODBERRY = "woodberry"
WOODBERRY_SOURCE_ID = "WOODBERRY_ACCESS"
WOODBERRY_URL = "https://library.harvard.edu/libraries/woodberry-poetry-room/about/accessibility"
WOODBERRY_LABEL = "Woodberry Poetry Room"
WOODBERRY_LIBCAL_ID = "8235"
HEADING = "Accessibility of the Woodberry Poetry Room"
# SHA-256 of the normalized sections reviewed for the Quincy approach and public check-in.
REVIEWED_APPROACH = "52dedfd206c28ff5b8e99c166d7dc38409d035dd1ca74f18691b86a0f811bcc2"
REVIEWED_VISITOR_ACCESS = "38d50a1d195d279fee68ad7bb0e8734c58e3d69d4c21288f71e8ea0e9aafb385"


def check_woodberry_access(html):
    """Keep the facility, public-purpose statement and entrance in one source scope."""
    page = PageText()
    page.feed(html)
    lines = page.text().splitlines()
    if lines.count(HEADING) != 1:
        raise ValueError("The reviewed Woodberry entrance information is missing")
    heading = lines.index(HEADING)
    start = lines.index("Access", heading + 1)
    end = lines.index("Location", start + 1)
    approach_digest = sha256("\n".join(lines[heading + 1:start]).encode()).hexdigest()
    access_digest = sha256("\n".join(lines[start + 1:end]).encode()).hexdigest()
    if (approach_digest != REVIEWED_APPROACH or access_digest != REVIEWED_VISITOR_ACCESS
            or lines[end + 1:end + 3] != ["Lamont Library, Room 330", "11 Quincy Street"]):
        raise ValueError("The Woodberry entrance or visitor requirements need review")


def woodberry_view(rows, hours, now, max_age):
    """An unreadable current access page cannot grant an outdoor service route."""
    window, close = hours.at(WOODBERRY, now) if hours else ("UNKNOWN", None)
    row = next((r for r in rows if r["id"] == WOODBERRY_SOURCE_ID and r["url"] == WOODBERRY_URL), None)
    expiry = row["checked_at"] + max_age if row and row["status"] == "FETCHED" and row.get("woodberry_access") else None
    verified = bool(expiry and row["checked_at"] <= now < expiry)
    view = {"label": WOODBERRY_LABEL, "schedule": window, "policy_confirmed": verified, "source": WOODBERRY_URL,
            "calendar_closing_at": close.isoformat() if close else None}
    if verified:
        view["valid_until"] = expiry.isoformat()
    return view
