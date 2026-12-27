"""Read the latest linked Cambridge minutes as an advisory, outside routing state."""
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from harvard_city_minutes_modern import qualify_modes, scan
from harvard_city_minutes_trial import ROAD
from harvard_notices import MONTHS, NY
from harvard_sources import MAX_BYTES


WEEKLY_INDEX = "https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights"
PDF_DATE = re.compile(r"(?<!\d)(\d{2})(\d{2})(20\d{2})(?!\d)")
REVISED_PDF_DATE = re.compile(r"(?:meeting)?minutes([0-9]{2})([0-9]{2})(20[0-9]{2})[0-9]\.pdf", re.I)
YEAR_PATH = re.compile(r"/constructionmeetingminutes/(20\d{2})/[^/]+\.pdf$", re.I)
WEEK_LABEL = re.compile(rf"Week of ({'|'.join(MONTHS)}) (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (20\d{{2}}))?", re.I)
VEHICLE_DIVERSION = re.compile(r"\b(?:motor\s+)?(?:vehicles?|vehicular\s+traffic)\s+(?:are\s+|will\s+be\s+|is\s+)?"
                               r"(?:being\s+)?(?:detoured|diverted|rerouted)\s+(?:down|along|via|onto|to)\s+"
                               r"(?P<destination>[^.;]+?)(?=\s+(?:and|but|while)\s+)", re.I)
OPEN_SIDEWALKS = re.compile(r"\b(?:the\s+)?sidewalks\s+(?:on\s+both\s+sides\s+)?"
                            r"(?:will\s+)?(?:remain|stay)\s+open\b", re.I)
DIVERSION_CONFLICT = re.compile(r"\b(?:close[ds]?|closures?|block(?:ed|ing)?|shut\s?down|restricted|except|unless|"
                                r"opposite|alternative|temporarily\s+unavailable)\b", re.I)


def cambridge_url(url):
    location = urlsplit(url)
    return location.scheme == "https" and location.netloc.lower() in {"www.cambridgema.gov", "cambridgema.gov"}


class AmbiguousWeeklyLink(ValueError):
    """Distinct official URLs compete for the same revised weekly report."""


class CambridgeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not cambridge_url(newurl):
            raise ValueError("The weekly source redirected outside the Cambridge host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_bytes(url, *, maximum=MAX_BYTES):
    if not cambridge_url(url):
        raise ValueError("The weekly source is not a Cambridge HTTPS URL")
    request = Request(url, headers={"User-Agent": "HarvardWalk source review/1.0"})
    with build_opener(CambridgeRedirect()).open(request, timeout=12) as response:
        raw = response.read(maximum + 1)
        if len(raw) > maximum or not cambridge_url(response.url):
            raise ValueError("The weekly source exceeds its expected size or location")
        return raw


class LinkedMinutes(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.labels = {}
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                url = urljoin(WEEKLY_INDEX, href)
                self.links.append(url)
                self.anchor = url, []
            else:
                self.anchor = None

    def handle_data(self, data):
        if self.anchor:
            self.anchor[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            url, text = self.anchor
            self.labels.setdefault(url, set()).add(" ".join("".join(text).split()))
            self.anchor = None


def revision_matches_label(meeting, labels):
    dated_labels = [match for label in labels if (match := WEEK_LABEL.fullmatch(label))]
    return bool(dated_labels) and all(
        MONTHS[match[1].lower()] == meeting.month and int(match[2]) == meeting.day
        and (match[3] is None or int(match[3]) == meeting.year) for match in dated_labels
    )


def last_linked_minutes(index, today, *, numeric_revisions=False):
    links = LinkedMinutes()
    links.feed(index.decode("utf-8", errors="replace"))
    candidates, revised = set(), set()
    for url in links.links:
        path = urlsplit(url).path
        year = YEAR_PATH.search(path)
        filename = path.rsplit("/", 1)[-1]
        token = PDF_DATE.search(filename)
        revision = numeric_revisions and token is None and REVISED_PDF_DATE.fullmatch(filename)
        token = token or revision
        if not year or not token or token[3] != year[1] or not cambridge_url(url):
            continue
        try:
            meeting = date(int(token[3]), int(token[1]), int(token[2]))
        except ValueError:
            continue
        if revision and not revision_matches_label(meeting, links.labels.get(url, ())):
            continue
        if meeting <= today:
            pair = meeting, url
            candidates.add(pair)
            if revision:
                revised.add(pair)
    if not candidates:
        raise ValueError("No verifiably dated Cambridge minutes link was found")
    latest = max(candidates)
    same_day = {candidate for candidate in candidates if candidate[0] == latest[0]}
    if len(same_day) > 1 and same_day & revised:
        raise AmbiguousWeeklyLink("Multiple official PDF links share the latest revised meeting date")
    return latest


def protect_open_sidewalk_diversion(claim):
    """Treat explicit sidewalk continuity as scope evidence on a vehicle detour."""
    if claim["action"] != "DIVERT" or set(claim["modes"]) != {"foot", "motor_vehicle"}:
        return claim
    quote = claim["quote"]
    diversion = VEHICLE_DIVERSION.search(quote)
    if not diversion or quote[:diversion.start()].strip() or DIVERSION_CONFLICT.search(quote):
        return claim
    access = OPEN_SIDEWALKS.search(quote, diversion.end())
    if (not access or not re.fullmatch(r"\s+(?:and|but|while)\s+", quote[diversion.end():access.start()], re.I)
            or not re.fullmatch(r"\s*[.!?]?\s*", quote[access.end():])):
        return claim
    road = ROAD.search(diversion["destination"])
    return {**claim, "modes": ["motor_vehicle"], "scope": "road", "road": None,
            "protected_sidewalk_quote": access[0], "detour_destination": road[0].strip() if road else diversion["destination"].strip(),
            "review_required": True, "activation": None, "clears_previous_restrictions": False}


def checked_weekly_minutes(now=None, fetch=fetch_bytes, *, numeric_revisions=True):
    now = now or datetime.now(NY)
    status = {"source": WEEKLY_INDEX, "status": "UNAVAILABLE", "checked_at": now.isoformat(),
              "review_required": True, "activation": None, "clears_previous_restrictions": False}
    try:
        index = fetch(WEEKLY_INDEX)
        meeting, url = last_linked_minutes(index, now.date(), numeric_revisions=numeric_revisions)
        status.update(report_url=url, meeting_date=meeting.isoformat(), index_sha256=sha256(index).hexdigest())
        raw = fetch(url)
        if not raw.startswith(b"%PDF-"):
            raise ValueError("The latest minutes link did not return a PDF")
        status["report_sha256"] = sha256(raw).hexdigest()
        parsed = scan(raw, modern=True, expected_meeting=meeting)
    except AmbiguousWeeklyLink as error:
        return {**status, "status": "REVIEW_REQUIRED", "error": str(error)}
    except (OSError, ValueError, ImportError, RuntimeError) as error:
        return {**status, "error": str(error)}
    if parsed.get("meeting_date") != meeting.isoformat():
        return {**status, "status": "REVIEW_REQUIRED",
                "error": parsed.get("error", "Printed meeting date disagrees with the linked report")}
    initial, _ = qualify_modes(parsed["claims"])
    candidates = [protect_open_sidewalk_diversion(claim) for claim in initial]
    no_work = [note for note in parsed["advisories"] if note["kind"] == "no_public_row_work_reported"]
    return {**status, "status": "PARSED", "age_days": (now.date() - meeting).days,
            "archived": (now.date() - meeting).days >= 8,
            "project_rows": len(parsed["rows"]), "no_public_row_work": no_work,
            "other_institution_notes": len(parsed["advisories"]) - len(no_work),
            "protected_sidewalk_diversions": sum("protected_sidewalk_quote" in claim for claim in candidates),
            "pedestrian_candidate_count": sum("foot" in claim["modes"] for claim in candidates)}
