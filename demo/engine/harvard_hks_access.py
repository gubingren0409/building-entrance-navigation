"""Interpret the published HKS Central Quad access policy at entrance scope."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re

from harvard_notices import NY
from harvard_sources import PageText


HKS_POLICY_URL = "https://www.hks.harvard.edu/more/about/policies/building-access-and-visitor-policy"
HKS_POLICY_ID = "HKS_BUILDING_ACCESS"
HKS_CONTACT_URL = "https://www.hks.harvard.edu/more/contact-us"
HKS_MAP_URL = "https://www.hks.harvard.edu/sites/default/files/about_us/HKS_Campus_Map.pdf"
BELFER = "hks_belfer_entrance"
TAUBMAN = "hks_taubman_entrance"
WEXNER = "hks_wexner_courtyard"
DOORS = {BELFER: "Belfer entrance", TAUBMAN: "Taubman entrance"}
CONTACT_DOOR_NAMES = {"belfer": BELFER, "taubman": TAUBMAN}
CONTACT_DOOR_SUBJECT = re.compile(r"(?:the\s+)?(Belfer|Taubman)\s+(?:entrance|door)", re.I)
CONTACT_SHARED_DOOR_SUBJECT = re.compile(
    r"(?:the\s+)?(Belfer|Taubman)\s+and\s+(?:the\s+)?(Belfer|Taubman)\s+(?:entrances|doors)",
    re.I,
)
WEXNER_LABEL = "Wexner Courtyard entrance"
HKS_DIRECTIONS_URL = "https://www.hks.harvard.edu/centers/cid/contact-us"
MONTH_DATE = r"[A-Z][a-z]+ \d{1,2}, \d{4}"
CLOSURES = re.compile(
    rf"^Belfer and Taubman Entrances:\s*Closed from (?P<start>{MONTH_DATE}),?\s+"
    rf"through (?:(?P<weekday>[A-Z][a-z]+),\s+)?(?P<end>{MONTH_DATE})\.$",
    re.MULTILINE,
)
HUID_HOURS = re.compile(
    r"^Wexner Courtyard Entrance:\s*Open to HU ID holders daily,\s*"
    r"(?P<first>\d{1,2}:\d{2} [AP]M)\s*[-–—]\s*(?P<last>\d{1,2}:\d{2} [AP]M)\.$",
    re.MULTILINE,
)
VISITOR_PHOTO_ID = re.compile(
    r"All guests and visitors must enter campus through the Wexner Courtyard entrance "
    r"and present a valid photo ID to Security\."
)
EVENT_GUEST_LIST = "a complete attendee list must be submitted through the HKS Invited Guest Form before the event date"


def contact_door_targets(subject, source):
    """Name physical entrance groups mentioned on the Kennedy School contact page."""
    if source != HKS_CONTACT_URL:
        return ()
    subject = subject.strip()
    if shared := CONTACT_SHARED_DOOR_SUBJECT.fullmatch(subject):
        names = tuple(name.casefold() for name in shared.groups())
    else:
        parts = re.split(r"\s+and\s+", subject, maxsplit=2, flags=re.I)
        matches = [CONTACT_DOOR_SUBJECT.fullmatch(part) for part in parts]
        if len(matches) > 2 or not all(matches):
            return ()
        names = tuple(match[1].casefold() for match in matches)
    return tuple(CONTACT_DOOR_NAMES[name] for name in names) if len(set(names)) == len(names) else ()


@dataclass(frozen=True)
class HKSAccess:
    starts: date
    ends_exclusive: date
    huid_opens: time
    huid_closes: time
    guest_photo_id: bool
    event_guests_registered: bool

    def restrictions(self):
        """Two named accesses are restricted, with no restriction carried into the building."""
        return [
            {"target": key, "label": label, "action": "CLOSE", "scope": "campus_entrance",
             "mode": "foot", "start_local_date": self.starts.isoformat(),
             "end_exclusive_local_date": self.ends_exclusive.isoformat(),
             "phase": "published_schedule", "observed_field_state": "UNKNOWN"}
            for key, label in DOORS.items()
        ]

    def view(self, arrival, identity):
        arrival = arrival.astimezone(NY)
        local = arrival.time()
        active = self.starts <= arrival.date() < self.ends_exclusive
        response = {
            "policy_url": HKS_POLICY_URL, "map_url": HKS_MAP_URL,
            "assessment": "PUBLISHED_RESTRICTION" if active else "OUTSIDE_PUBLISHED_WINDOW",
            "arrival_local": arrival.isoformat(), "restrictions": self.restrictions(),
            "field_passage_verified": False,
        }
        if not active:
            return response
        alternative = {"target": WEXNER, "label": WEXNER_LABEL, "interior_access_granted": False}
        if identity == "harvard_id":
            alternative.update(
                status="PUBLISHED_HUID_WINDOW" if self.huid_opens <= local < self.huid_closes else "HUID_WINDOW_CLOSED",
                published_hours=[self.huid_opens.strftime("%H:%M"), self.huid_closes.strftime("%H:%M")],
            )
        elif identity == "visitor" and self.guest_photo_id:
            alternative.update(status="CHECK_IN_REQUIRED", photo_id_required=True,
                               event_guest_registration_required=self.event_guests_registered,
                               visitor_hours_verified=False)
        else:
            alternative["status"] = "IDENTITY_OR_PERMISSION_UNVERIFIED"
        response["alternative"] = alternative
        return response


def parse_hks_policy(raw, url):
    if url != HKS_POLICY_URL:
        raise ValueError("The HKS winter policy requires the official policy URL")
    parser = PageText()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("windows-1252")
    parser.feed(text)
    lines = "\n".join(" ".join(line.split()) for line in parser.text().splitlines())
    central = re.search(r"^Central Quad Buildings\b[^\n]*\n(?P<section>.*?)^124 Mount Auburn",
                        lines, re.MULTILINE | re.DOTALL)
    if central is None or len(re.findall(r"^Central Quad Buildings\b", lines, re.MULTILINE)) != 1:
        raise ValueError("Central Quad scope is missing or ambiguous in the official HKS access policy")
    entries = set(central["section"].splitlines()) - {""}
    closure_rows = [match for entry in entries if (match := CLOSURES.fullmatch(entry))]
    hours_rows = [match for entry in entries if (match := HUID_HOURS.fullmatch(entry))]
    if len(entries) != 2 or len(closure_rows) != 1 or len(hours_rows) != 1:
        raise ValueError("The HKS entrance restrictions or the alternate HUID hours are unresolved or conflicting")
    dates, hours = closure_rows[0], hours_rows[0]
    starts = datetime.strptime(dates["start"], "%B %d, %Y").date()
    inclusive_end = datetime.strptime(dates["end"], "%B %d, %Y").date()
    opens = datetime.strptime(hours["first"], "%I:%M %p").time()
    closes = datetime.strptime(hours["last"], "%I:%M %p").time()
    if starts > inclusive_end or opens >= closes:
        raise ValueError("The published date or HUID hours are inconsistent")
    if dates["weekday"] and inclusive_end.strftime("%A") != dates["weekday"]:
        raise ValueError("The stated weekday disagrees with the last day of the HKS restrictions")
    visitor_text = " ".join(lines.split())
    return HKSAccess(starts, inclusive_end + timedelta(days=1), opens, closes,
                     bool(VISITOR_PHOTO_ID.search(visitor_text)), EVENT_GUEST_LIST in visitor_text)
