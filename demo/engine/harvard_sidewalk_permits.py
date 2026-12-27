"""Fetch bounded Cambridge sidewalk permits as address-level advisories."""
from datetime import datetime
from hashlib import sha256
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from harvard_eliot_house import WALKWAY as ELIOT_HOUSE_WALKWAY, matches_eliot_house_permit
from harvard_graph import PROJECT
from harvard_jfk_detour import PERMIT_ID as JFK_PERMIT_ID, WALKWAY as JFK_WALKWAY
from harvard_notices import NY


SOURCE = "https://data.cambridgema.gov/Public-Works/Sidewalk-Obstruction-Permits/vydm-qk5p"
DAILY_RULE = "https://www.cambridgema.gov/departments/publicworks/news/2023/12/changestoconstructionpermitfeeseffectivejanuary1,2024"
API = "https://data.cambridgema.gov/resource/vydm-qk5p.json"
BOUNDS = (42.367, 42.380, -71.125, -71.111)
COLUMNS = ("id", "start_date", "end_date", "issue_date", "full_address", "latitude", "longitude", "status",
           "permit_type", "obstruction_type", "sidewalk_travel_lane_maintained", "work_standard_hours",
           "obstruction_length_ft", "location_description")
RECORD_LIMIT = 100
BODY_LIMIT = 100_000
PERMIT_POLL_SECONDS = 900
JFK_WORK_DESCRIPTION = (
    "need access to the corner window at 48 jfk (window located on the john f kennedy street. "
    "we have dumpster permit for the parking spots jfk-0028 & jfk-0026. would need to block the sidewalk "
    "along the same location from the entrance of the 48 jfk building through edge of winthrop street/jfk street."
)


def query_url(day):
    south, north, west, east = BOUNDS
    local_day = day.isoformat() + "T00:00:00"
    where = (f"latitude between {south} and {north} and longitude between {west} and {east} "
             f"and start_date <= '{local_day}' and (end_date is null or end_date >= '{local_day}')")
    return API + "?" + urlencode({"$select": ",".join(COLUMNS), "$where": where,
                                  "$order": "id", "$limit": RECORD_LIMIT})


def calendar_date(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None or stamp.time() != datetime.min.time():
        raise ValueError("Unexpected permit calendar date")
    return stamp.date()


def matches_jfk_frontage_permit(row, address):
    description = row.get("location_description")
    return (row["id"] == JFK_PERMIT_ID and address.casefold() == "48 jfk st"
            and row["obstruction_type"] == "Daily Closure" and row.get("obstruction_length_ft") == "25"
            and row.get("sidewalk_travel_lane_maintained") in (None, "No")
            and isinstance(description, str) and " ".join(description.casefold().split()) == JFK_WORK_DESCRIPTION)


def permit_rows(body, day):
    rows = json.loads(body)
    if not isinstance(rows, list) or len(rows) >= RECORD_LIMIT:
        raise ValueError("The permit query returned an invalid or incomplete page")
    permitted = []
    refused = 0
    for row in rows:
        if not isinstance(row, dict) or any(not isinstance(row.get(key), str)
                                           for key in ("id", "status", "obstruction_type", "permit_type")):
            raise ValueError("The Cambridge permit schema needs review")
        if (row["status"] != "Active" or row["permit_type"] != "Sidewalk Obstruction"
                or row["obstruction_type"] not in {"Closure", "Daily Closure"}):
            continue
        try:
            first, last, issue = (calendar_date(row[k]) for k in ("start_date", "end_date", "issue_date"))
            lat, lon = float(row["latitude"]), float(row["longitude"])
            south, north, west, east = BOUNDS
            if not (south <= lat <= north and west <= lon <= east and first <= day <= last and issue <= day):
                raise ValueError("Permit outside its review window")
            identifier = row["id"]
            address = row["full_address"].partition(",")[0].strip()
            if not (isinstance(identifier, str) and identifier.isascii() and identifier.isdigit()
                    and 1 <= len(address) <= 100 and all(c.isprintable() for c in address)):
                raise ValueError("Unrecognized permit address or ID")
            xy = PROJECT.transform(lon, lat)
            if not all(map(math.isfinite, xy)):
                raise ValueError("Unprojectable address")
        except (KeyError, ValueError, TypeError, AttributeError):
            refused += 1
            continue
        allowed_lane = row.get("sidewalk_travel_lane_maintained")
        permit = {"id": identifier, "address": address, "xy": xy, "start_date": first.isoformat(),
                  "end_date": last.isoformat(), "kind": row["obstruction_type"],
                  "standard_daily_hours": row["obstruction_type"] == "Daily Closure" and row.get("work_standard_hours") == "Yes",
                  "lane_recorded": allowed_lane if allowed_lane in ("Yes", "No") else None}
        if matches_eliot_house_permit(row, address):
            permit["walkway_scope"] = ELIOT_HOUSE_WALKWAY
        elif matches_jfk_frontage_permit(row, address):
            permit.update(walkway_scope=JFK_WALKWAY, work_reason="Window work by Winthrop Street")
        permitted.append(permit)
    if len({p["id"] for p in permitted}) != len(permitted):
        raise ValueError("A permit identifier appeared more than once")
    return tuple(permitted), refused


def fetch_permits():
    checked = datetime.now(NY)
    day = checked.date()
    url = query_url(day)
    try:
        request = Request(url, headers={"User-Agent": "UniversityWalkingResearch/1.0", "Accept": "application/json"})
        with urlopen(request, timeout=10) as response:
            if response.url != url or response.headers.get_content_type() != "application/json":
                raise ValueError("Unexpected Cambridge data response")
            body = response.read(BODY_LIMIT + 1)
        if len(body) > BODY_LIMIT:
            raise ValueError("Permit response exceeds the byte limit")
        permits, refused = permit_rows(body, day)
        return {"status": "FETCHED", "checked_at": checked, "permits": permits, "refused_rows": refused,
                "sha256": sha256(body).hexdigest()}
    except (OSError, ValueError, UnicodeError):
        return {"status": "UNAVAILABLE", "checked_at": checked}


def permit_view(row, now):
    view = {"source": SOURCE, "daily_rule": DAILY_RULE, "status": "CHECKING", "checked_at": None, "permits": ()}
    if row is None or row["checked_at"] > now:
        return view
    checked, local = row["checked_at"].astimezone(NY), now.astimezone(NY)
    status = row["status"]
    if status == "FETCHED" and (local.date() != checked.date()
                                or now.timestamp() - checked.timestamp() > 2 * PERMIT_POLL_SECONDS):
        status = "STALE"
    if status != "FETCHED":
        return {**view, "status": status, "checked_at": checked.isoformat()}
    within_hours = local.weekday() < 5 and 7 <= local.hour < 18
    permits = tuple({**permit, "within_standard_hours": within_hours} if permit["standard_daily_hours"] else permit
                    for permit in row["permits"])
    return {**view, "status": status, "checked_at": checked.isoformat(), "permits": permits}
