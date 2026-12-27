"""Publisher guidance for Memorial Drive by Eliot House."""
from datetime import datetime
from hashlib import sha256

from harvard_notices import NY
from harvard_sources import PageText


URL = "https://transportation.harvard.edu/news/2025/06/parking-impacts-during-eliot-house-renewal-project"
DIAGRAM = (
    "https://transportation.harvard.edu/sites/g/files/omnuum12016/files/2025-06/"
    "Eliot%20Renewal_Traffic%20Diagram.jpg"
)
TITLE = "Parking impacts during Eliot House renewal project"
DATE = "June 04, 2025"
ARTICLE_DIGEST = "107cee578ce42c5852769e3b635af4cda306dccc38e44f5af86e5c3bdaec7281"
MAX_ARTICLE_BYTES = 1_000_000


def read_advisory(body, checked_at):
    row = {"status": "REVIEW_REQUIRED", "checked_at": checked_at, "sha256": sha256(body).hexdigest()}
    try:
        parser = PageText()
        parser.feed(body.decode("utf8"))
        lines = parser.text().splitlines()
        start, = [index for index, (title, date) in enumerate(zip(lines, lines[1:]), start=1)
                  if (title, date) == (TITLE, DATE)]
        end, = [index for index, line in enumerate(lines) if line == "See also:" and index > start]
    except ValueError:
        return row
    # Page-wide presentation changes are allowed. A changed article needs review.
    digest = sha256("\n".join(lines[start:end]).encode()).hexdigest()
    if digest == ARTICLE_DIGEST:
        row.update(status="PUBLISHER_GUIDANCE", published_on="2025-06-04", article_sha256=digest)
    return row


def fetch_house_advisory():
    unavailable = {"status": "UNAVAILABLE"}
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return {**unavailable, "checked_at": datetime.now(NY), "reason": "PLAYWRIGHT_UNAVAILABLE"}
    try:
        with sync_playwright() as client:
            context = client.request.new_context()
            response = context.get(URL, timeout=12000, max_redirects=0)
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            length = response.headers.get("content-length")
            if (response.status != 200 or content_type != "text/html"
                    or (length is not None and int(length) > MAX_ARTICLE_BYTES)):
                return {**unavailable, "checked_at": datetime.now(NY), "http_status": response.status}
            body = response.body()
    except (OSError, Error, ValueError):
        return {**unavailable, "checked_at": datetime.now(NY)}
    now = datetime.now(NY)
    if len(body) > MAX_ARTICLE_BYTES:
        return {**unavailable, "checked_at": now}
    return read_advisory(body, now)


def house_advisory_view(latest, now, fresh_seconds):
    view = {"source": URL, "official_diagram": DIAGRAM, "status": "CHECKING", "checked_at": None,
            "site_status": "UNKNOWN", "route_coverage": "DETOUR_NOT_ROUTABLE"}
    if latest is None or latest["checked_at"] > now:
        return view
    view.update(latest, checked_at=latest["checked_at"].isoformat())
    if view["status"] == "PUBLISHER_GUIDANCE" and (now - latest["checked_at"]).total_seconds() > fresh_seconds:
        view["status"] = "STALE"
    return view
