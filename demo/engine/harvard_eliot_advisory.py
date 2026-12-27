"""Read the MassDOT Eliot Bridge advisory for display outside the route graph."""
from datetime import datetime
from hashlib import sha256
import re
from subprocess import PIPE, SubprocessError, run

from harvard_notices import NY
from harvard_sources import PageText


URL = "https://www.mass.gov/info-details/traffic-and-construction-updates-eliot-bridge-preservation"
DETOUR = "https://www.mass.gov/doc/eliot-bridge-detours-1222026/download"
LOOK_AHEAD = re.compile(r"Look-ahead: ([A-Za-z]+ \d{1,2}, \d{4})\s+[-–—]\s+.+", re.I)
CLOSURE = re.compile(
    r"the north sidewalk and Cambridge-side pedestrian tunnel will remain closed until "
    r"([A-Za-z]+ \d{4}) in support of the Department of Conservation and Recreation[’']s "
    r"\(DCR\) Memorial Drive Greenway Improvements?(?: project)?", re.I,
)
REVIEWED_CONTEXT = frozenset({
    "there are no anticipated roadway impacts during this period",
    "please see the first detour graphic below",
    "the boston-side arch will remain closed to boat traffic for storage of the barge",
    "please see the second graphic below",
})

# OSM geometry reviewed against the sides of the bridge and its footprint.
# The tunnel is shown at its candidate core, whose exact portals are unknown.
MAP_FEATURES = (
    {"kind": "north_sidewalk", "way": 118278979,
     "lonlat": ((-71.1336357, 42.3715252), (-71.1323588, 42.3721056))},
    {"kind": "south_sidewalk_context", "way": 118278953,
     "lonlat": ((-71.1334979, 42.3713584), (-71.1322191, 42.3719373))},
    {"kind": "tunnel_core_candidate", "way": 843894519,
     "lonlat": ((-71.13355489196567, 42.37159104220661), (-71.133548, 42.3715855),
                (-71.13338487838956, 42.37138435122151))},
)


def parse_advisory(body):
    parser = PageText()
    parser.feed(body.decode("utf8"))
    lines = parser.text().splitlines()
    versions = [(index, match[1]) for index, line in enumerate(lines) if (match := LOOK_AHEAD.fullmatch(line))]
    if len(versions) != 1:
        raise ValueError("The MassDOT look-ahead heading needs review.")
    index, heading = versions[0]
    try:
        impacts = lines.index("Travel impacts", index + 1, index + 8)
        operations = lines.index("Operations", impacts + 1, impacts + 10)
        statements = re.split(r"\.\s+", " ".join(lines[impacts + 1:operations]).removesuffix("."))
        matches = [(statement, CLOSURE.fullmatch(statement)) for statement in statements]
        months = [match[1] for _, match in matches if match]
        if len(months) != 1 or any(not match and sentence.casefold() not in REVIEWED_CONTEXT
                                   for sentence, match in matches):
            raise ValueError("Unrecognized closure statement")
        start_date = datetime.strptime(heading, "%B %d, %Y").date()
        month = datetime.strptime(months[0], "%B %Y").date()
        if month <= start_date:
            raise ValueError("End month precedes look-ahead")
    except ValueError as error:
        raise ValueError("The MassDOT travel impacts need review.") from error
    return {"look_ahead_from": start_date.isoformat(), "end_month": month.isoformat()[:7],
            "sha256": sha256(body).hexdigest()}


def fetch_advisory():
    # This public HTML endpoint responds differently to client transports. Keep
    # the working curl request outside the campus refresh and routing threads.
    try:
        completed = run(["curl", "--disable", "--silent", "--show-error", "--fail",
                         "--proto", "=https", "--max-time", "12", "--max-filesize", "1000000",
                         "--write-out", "\n%{http_code} %{content_type}", URL],
                        stdout=PIPE, stderr=PIPE, timeout=14, check=True)
        body, headers = completed.stdout.rsplit(b"\n", 1)
        if not re.match(rb"200 text/html(?:;|$)", headers) or len(body) > 1_000_000:
            raise ValueError("Unexpected MassDOT response")
    except (OSError, SubprocessError, ValueError):
        return {"status": "UNAVAILABLE", "checked_at": datetime.now(NY)}
    checked_at = datetime.now(NY)
    try:
        parsed = parse_advisory(body)
    except ValueError:
        return {"status": "REVIEW_REQUIRED", "checked_at": checked_at, "sha256": sha256(body).hexdigest()}
    return {"status": "PARSED", "checked_at": checked_at, **parsed}


def advisory_view(latest, last_known, now, fresh_seconds):
    view = {"source": URL, "official_detour": DETOUR, "route_coverage": "OUTSIDE_ROUTING_GRAPH",
            "status": "CHECKING", "checked_at": None, "last_verified_at": None, "map_features": MAP_FEATURES}
    if latest is None or latest["checked_at"] > now:
        return view
    view.update(status=latest["status"], checked_at=latest["checked_at"].isoformat())
    if last_known and last_known["checked_at"] <= now:
        view.update(last_verified_at=last_known["checked_at"].isoformat(), sha256=last_known["sha256"],
                    look_ahead_from=last_known["look_ahead_from"], end_month=last_known["end_month"])
    if latest["status"] != "PARSED":
        return view
    day = now.astimezone(NY).date().isoformat()
    if (now - latest["checked_at"]).total_seconds() > fresh_seconds:
        view["status"] = "STALE"
    elif latest["look_ahead_from"] <= day < latest["end_month"] + "-01":
        view["status"] = "PUBLISHED_CLOSURE"
    else:
        view["status"] = "TIMING_UNCERTAIN"
    return view
