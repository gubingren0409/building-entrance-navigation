"""Poll the official library calendar and known official access pages."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from functools import cache, cached_property
from hashlib import sha256
from threading import Lock, Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import json
import re
import math
import sqlite3

from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from harvard_graph import Start
from harvard_notices import LAMONT_SHARED_APPROACH
from harvard_navigation import (
    BUILDINGS, DOOR_TARGETS, LAMONT_AUTOMATIC, LAMONT_STANDARD, LAMONT_STANDARD_ENTRANCE,
    OFFICIAL_ENTRANCE_LOCATIONS, WIDENER_MAIN, Navigation, encode_claim, release_matches,
)
from harvard_crosswalk_network import (CROSSWALK_SOURCE_URLS, DISCOVERED_BRATTLE, brattle_scope, dpw_news_article,
                                       load_reviewed_graph)
from harvard_celebration_archive import CELEBRATION_ID, CELEBRATION_URL, celebration_history, entry_only
from harvard_eliot_advisory import advisory_view, fetch_advisory
from harvard_east_river import load_east_river
from harvard_eliot_house import WALKWAY as ELIOT_HOUSE_WALKWAY, eliot_house_choice
from harvard_eliot_house_advisory import fetch_house_advisory, house_advisory_view
from harvard_memorial_coverage import explain_origin
from harvard_quincy_approach import load_quincy_approach
from harvard_church_approach import load_church_approach
from harvard_hks_access import HKS_POLICY_ID, HKS_POLICY_URL, HKS_MAP_URL, WEXNER, parse_hks_policy
from harvard_hks_approach import HKSApproach, WEXNER_DOOR
from harvard_halls import HALLS, plan_hall
from harvard_hks_join import HKSJoin
from harvard_woodberry import WOODBERRY, WOODBERRY_LABEL, WOODBERRY_SOURCE_ID, WOODBERRY_URL, check_woodberry_access, woodberry_view
from harvard_jfk_detour import FRONTAGE_PAIRS, PERMIT_ID, WALKWAY, extend_links
from harvard_jfk_extension import extend_jfk
from harvard_notices import NY, at, extract
from harvard_library_hours import PublishedHours, calendar_today, current_calendar_close, posted_calendar
from harvard_notice_archive import RESPONSE_BYTES, reviewed_claim
from harvard_notice_state import (ACCEPTED_NOTICE_STATES, CROSSWALK_REVIEW_REQUIRED, NoticeState, reviewed_watch_id,
                                  valid_crosswalk_review)
from harvard_sources import MANIFEST, MAX_BYTES, PageText, read_playwright_html
from harvard_discovery import DPW_INDEX, INDEXES, discover, discovered_notice_id
from harvard_project_feed import (CrosswalkScheduleReview, current_plaza_schedule, discovered_crosswalk_article,
                                  project_notices, reviewed_crosswalk_article)
from harvard_public_yard import VISITOR_SOURCE_ID, VISITOR_URL, parse_visit_period, visitor_evidence
from harvard_reviewed_footway import load_reviewed_footway
from harvard_scoped_footway_masks import compose_footway_masks
from harvard_sidewalk_permits import PERMIT_POLL_SECONDS, fetch_permits, permit_view
from harvard_structured import interpret
from harvard_advisories import published_items, supplementary
from harvard_surveyed_approach import SurveyedApproach
from harvard_weekly_minutes_source import WEEKLY_INDEX, checked_weekly_minutes
from harvard_widener_north_join import reviewed_morgan_interior
from harvard_johnston_gate import (
    IDENTITY_URL as JOHNSTON_IDENTITY, NAME as JOHNSTON_NAME, NODES as JOHNSTON_NODES,
    POI as JOHNSTON_POI, TARGET as JOHNSTON_TARGET, reviewed_johnston,
)
from harvard_wadsworth_gate import (
    IDENTITY_URL as WADSWORTH_IDENTITY, NAME as WADSWORTH_NAME, NODES as WADSWORTH_NODES,
    POI as WADSWORTH_POI, TARGET as WADSWORTH_TARGET, reviewed_wadsworth,
)
from harvard_yard_connector import WALKING_SOURCE
from harvard_yard_policy import DEFAULT_POLICY, DEXTER_GATE_ID, ReviewedYardStore
from harvard_yard_publisher import YARD_SCHEDULE_ID, YARD_SCHEDULE_URL, parse_yard_gate_window, yard_gate_evidence

HOURS_URL = "https://libcal.library.harvard.edu/hours/"
SURVEYED_GATES = {"Solomon Gate": "solomon_gate", "Morgan Gate": "morgan_gate"}
GATE_TARGETS = {**SURVEYED_GATES, WADSWORTH_NAME: WADSWORTH_TARGET, JOHNSTON_NAME: JOHNSTON_TARGET}
GATE_LIST_NAMES = {"Solomon Gate": "Solomon", "Morgan Gate": "Widener",
                   WADSWORTH_NAME: "Wadsworth", JOHNSTON_NAME: "Johnston"}
YARD_ENTRY = "yard_entry"
YARD_ACCESS_PROFILES = frozenset({"visitor", "harvard_id", "unknown"})
WALKING_METRES_PER_SECOND = 1.2
WHOLE_FACILITY = re.compile(
    r"\b(?:entire (?:building|(?:(?:Widener|Houghton|Lamont) )?library)|"
    r"building-wide|evacuated (?:and searched )?the building)\b", re.I
)
NON_STARTUP_SOURCES = frozenset({VISITOR_SOURCE_ID, HKS_POLICY_ID, WOODBERRY_SOURCE_ID, *(key for key, _ in INDEXES)})
SOURCE_WORKERS = 5
KIOSK_SOURCE_ID = "KIOSK_PROJECT"
KIOSK_PROJECT_URL = CROSSWALK_SOURCE_URLS[KIOSK_SOURCE_ID]
PLAZA_FENCE_WAY = 1310961332
PLAZA_NOTICE_DISTANCE_M = 12.0
BRATTLE_SOURCES = frozenset(CROSSWALK_SOURCE_URLS)
LAMONT_HISTORY_ID = "E01"
LAMONT_HISTORY_URL = "https://www.hupd.harvard.edu/news/2026/12/timely-warning-bomb-threat-lamont-library"
WIDENER_ARCHIVE_PATHS = frozenset({
    "/gazette/story/2002/10/in-brief-37",
    "/gazette/story/2002/10/wideners-main-entrance-to-close-for-renovation",
    "/gazette/story/2003/04/main-entrance-first-floor-of-widener-library-reopens-april-14",
})
PUBLIC_CLIENT_SOURCES = {
    LAMONT_HISTORY_ID: LAMONT_HISTORY_URL, YARD_SCHEDULE_ID: YARD_SCHEDULE_URL,
    CELEBRATION_ID: CELEBRATION_URL,
}


@dataclass(frozen=True)
class SourceSnapshot:
    rows: tuple
    saved: dict
    releases: dict
    copies: tuple
    policy: object
    state_error: bool
    archive_warning: bool
    pending_kiosk: tuple | None
    pending_calendar: dict | None
    regional_latest: dict | None
    regional_last_known: dict | None
    permits: dict | None
    weekly_minutes: dict | None
    house_advisory: dict | None


def widener_archive_source(url):
    if not url or not url.startswith(("https://news.harvard.edu/", "https://www.thecrimson.com/")):
        return False
    source = urlsplit(url)
    path = source.path.rstrip("/")
    if source.hostname == "news.harvard.edu":
        return path in WIDENER_ARCHIVE_PATHS
    return path == "/article/2002/10/24/dazed-and-confused-in-widener-library"


def recent_routing_source(row, fresh_after, observed_now):
    return (row.get("id") not in NON_STARTUP_SOURCES and row.get("status") in ACCEPTED_NOTICE_STATES
            and "yard_gate_window" not in row and row.get("url") not in {LAMONT_HISTORY_URL, CELEBRATION_URL}
            and not widener_archive_source(row.get("url"))
            and fresh_after < row["checked_at"].timestamp() <= observed_now)


def locally_applicable_claims(text, url, checked):
    if url in {LAMONT_HISTORY_URL, CELEBRATION_URL} or widener_archive_source(url):
        return []
    claims = interpret(text, url, observed_at=checked)
    return [c for c in claims if c.scope != "building"
            or WHOLE_FACILITY.search(text[c.evidence_start:c.evidence_end])]


def completes_restriction(old, new, checked):
    return release_matches(old, new, checked) and (
        new.end is None or (old.end is not None and old.end <= new.end)
    )


def walking_restriction(claim):
    return claim.action in {"CLOSE", "LIMIT_ENTRY", "EVACUATE"} and claim.mode != "motor_vehicle"


def tracked_restrictions(row):
    """Return timed restrictions whose ending the source has yet to confirm."""
    if widener_archive_source(row.get("url")):
        return []
    checked = row["checked_at"]
    claims = row["claims"]
    return [
        claim for claim in claims
        if walking_restriction(claim)
        and claim.start is not None and (claim.end is None or checked.timestamp() < claim.end.timestamp())
        and not (claim.target == "yard" and claim.end is None
                 and claim.start.date() < checked.astimezone(NY).date())
        and not any(completes_restriction(claim, item, checked) for item in claims)
    ]


def preserves_restriction(old, new, checked):
    if completes_restriction(old, new, checked):
        return True
    if ((new.key, new.action, new.target, new.scope, new.mode, new.permission, new.gates)
            != (old.key, old.action, old.target, old.scope, old.mode, old.permission, old.gates)):
        return False
    starts_no_later = (new.start == old.start or
                       new.start is not None and old.start is not None and new.start <= old.start)
    ends_no_earlier = new.end == old.end or old.end is not None and new.end is not None and old.end <= new.end
    return starts_no_later and ends_no_earlier


def restriction_version(claim):
    return (claim.source, claim.key, claim.action, claim.target, claim.scope, claim.mode,
            claim.start.astimezone(NY).isoformat() if claim.start else None,
            claim.end.astimezone(NY).isoformat() if claim.end else None,
            claim.precision, claim.permission, claim.reason, claim.gates)


def pending_gate_restriction(claim):
    return (claim.target in GATE_TARGETS.values() and claim.scope in {"gate", "sidewalk"}
            and claim.start is None and claim.action in {"CLOSE", "LIMIT_ENTRY"} and claim.mode != "motor_vehicle")


def active_release_ends(windows, when):
    return [end for (_, end), (observed, source) in windows.items()
            if source != LAMONT_HISTORY_URL and not widener_archive_source(source)
            and observed <= when and (end is None or when < end)]


def watched_evidence(row):
    if widener_archive_source(row.get("url")):
        return ()
    return (*row.get("retained_claims", ()),
            *((row["checked_at"], claim) for claim in tracked_restrictions(row)),
            *((row["checked_at"], claim) for claim in row["claims"] if pending_gate_restriction(claim)))


def active_brattle_source(row, now):
    if row["id"] not in BRATTLE_SOURCES or row["status"] != "FETCHED" or row["checked_at"] > now:
        return False
    claims = row["claims"]
    return (len(claims) == 1 and all(claim.source == row["url"] and claim.start is not None and claim.end is not None
                                and claim.precision == "minute" and brattle_scope(
                                    claim.source, claim.target, claim.scope, claim.mode, claim.action)
                                for claim in claims) and any(claim.active(now) for claim in claims))


def additive_brattle_sources(rows, last_good, releases, now):
    """Only publish a newly evidenced restriction, leaving any older evidence intact."""
    additions = []
    for row in rows:
        if not active_brattle_source(row, now):
            continue
        prior = last_good.get(row["id"])
        if prior and prior["checked_at"] >= row["checked_at"]:
            continue
        previous = {restriction_version(claim) for _, claim in watched_evidence(prior)} if prior else set()
        if prior:
            previous.update(restriction_version(claim) for claim in prior["claims"])
        claims = {restriction_version(claim): claim for claim in row["claims"]}
        if not previous <= claims.keys():
            continue
        if any(claim.active(now) and not active_release_ends(releases.get(version, {}), now)
               for version, claim in claims.items() if version not in previous):
            additions.append(row)
    return tuple(additions)


def retain_crosswalk_reviews(prior, row):
    candidate = row if row["status"] in ACCEPTED_NOTICE_STATES else prior
    saved_windows = prior.get("crosswalk_disputed_windows", ()) if prior else ()
    incoming = () if row["status"] == "OUTDATED_ATTEMPT" else row.get("crosswalk_disputed_windows", ())
    if not saved_windows and not incoming:
        return candidate

    windows = {}
    for claim in (*saved_windows, *incoming):
        if not valid_crosswalk_review(claim, row) or row["checked_at"] >= claim.end:
            continue
        key = restriction_version(claim)
        if key not in windows or windows[key].observed_at < claim.observed_at:
            windows[key] = claim
    if windows:
        newest_review = max(claim.observed_at for claim in windows.values())
        if candidate is None or (candidate["status"] == CROSSWALK_REVIEW_REQUIRED and candidate["checked_at"] < newest_review):
            candidate = {**row, "status": CROSSWALK_REVIEW_REQUIRED, "claims": [],
                         "checked_at": newest_review}
        return {**candidate, "crosswalk_disputed_windows": tuple(windows.values()), "crosswalk_schedule_review": True}
    if candidate is None or candidate["status"] == CROSSWALK_REVIEW_REQUIRED:
        return None
    return {key: value for key, value in candidate.items()
            if key not in {"crosswalk_disputed_windows", "crosswalk_schedule_review"}}


def reconcile_rows(rows, last_good, verified_releases):
    last_good = dict(last_good)
    prior_closures = {restriction_version(claim): claim for prior in last_good.values()
                      for _, claim in watched_evidence(prior)}
    checked = []
    for row in rows:
        prior = last_good.get(row["id"])
        observation = row["checked_at"].timestamp()
        prior_observation = prior["checked_at"].timestamp() if prior else None
        if prior and observation < prior_observation:
            row = {**row, "status": "OUTDATED_ATTEMPT", "error": "A newer official observation is already recorded."}
        if prior and row["status"] == "FETCHED" and row["id"] != "D01":
            unresolved = [
                (confirmed, old) for confirmed, old in watched_evidence(prior)
                if not any(end is None or (old.end is not None and old.end <= end)
                           for end in active_release_ends(verified_releases.get(restriction_version(old), {}),
                                                          row["checked_at"]))
            ]
            missing = [(confirmed, old) for confirmed, old in unresolved
                       if not any(preserves_restriction(old, new, row["checked_at"]) for new in row["claims"])]
            if missing:
                supported = any(walking_restriction(c) and (c.start is not None or pending_gate_restriction(c))
                                for c in row["claims"])
                restored = any(release_matches(old, new, row["checked_at"]) for old in prior_closures.values()
                               for new in row["claims"] if new.action == "REOPEN")
                if supported or restored:
                    row = {**row, "status": "PARTIAL_UPDATE", "retained_claims": missing,
                           "error": "Some earlier restrictions were not confirmed or released by this update."}
                else:
                    row = {**row, "status": "UNRESOLVED_UPDATE",
                           "error": "A previously reported restriction could not be reconciled."}
        if (prior and row.get("url") == YARD_SCHEDULE_URL and row["status"] == "FETCHED"
                and observation == prior_observation and "yard_gate_window" in row and "yard_gate_window" in prior
                and row["yard_gate_window"] != prior["yard_gate_window"]):
            row = {**row, "yard_gate_window": None, "error": "Conflicting Yard gate windows have the same receipt time."}
        elif (prior and row["status"] in ACCEPTED_NOTICE_STATES and observation == prior_observation
                and any(row.get(key) != prior.get(key)
                        for key in ("claims", "visit_public_window", "yard_gate_window"))
                and not (row.get("hash") and row.get("hash") == prior.get("hash"))
                and not any(release_matches(old, new, row["checked_at"])
                            for _, old in watched_evidence(prior) for new in row["claims"])):
            row = {**row, "status": "OUTDATED_ATTEMPT", "error": "Conflicting observations have the same receipt time."}
        saved = retain_crosswalk_reviews(prior, row)
        if saved is not None:
            last_good[row["id"]] = saved
        else:
            last_good.pop(row["id"], None)
        checked.append(row)
    restorations = [(claim, row["checked_at"]) for row in checked if row["status"] in ACCEPTED_NOTICE_STATES
                    for claim in row["claims"] if claim.action == "REOPEN"
                    and claim.source != LAMONT_HISTORY_URL and not widener_archive_source(claim.source)]
    prior_closures.update({restriction_version(claim): claim for row in last_good.values()
                           for _, claim in watched_evidence(row)})
    releases = dict(verified_releases)
    for version, old in prior_closures.items():
        windows = {window: proof for window, proof in releases.get(version, {}).items()
                   if proof[1] != LAMONT_HISTORY_URL}
        for new, observed in restorations:
            if release_matches(old, new, observed):
                window = (new.start, new.end)
                proof = observed, new.source
                windows[window] = min(windows.get(window, proof), proof)
        if windows:
            releases[version] = windows
        else:
            releases.pop(version, None)
    return tuple(checked), last_good, releases


def event_revision_rows(events, *, fold_brattle=False):
    metadata = {"observed_at", "evidence_start", "evidence_end"}
    signatures = set()
    for event in events:
        row = {key: value for key, value in event.items() if key not in metadata}
        # A second copy of a currently enforced crossing notice does not change
        # its directed mask. Keep the source and exact evidence in status itself.
        if (fold_brattle and row.get("phase") == "announced" and row.get("precision") == "minute"
                and row.get("start") and row.get("end") and brattle_scope(
                    row["source"], row["target"], row["scope"], row["mode"], row["action"])):
            row.pop("source")
            row["target"] = DISCOVERED_BRATTLE
        signatures.add(json.dumps(row, sort_keys=True))
    return sorted(signatures)


def fetch_source_html(url, *, exact_url, public_client):
    request = Request(url, headers={"User-Agent": "UniversityWalkingResearch/1.0"})
    try:
        with urlopen(request, timeout=12) as response:
            body = response.read(MAX_BYTES + 1)
            if response.headers.get_content_type() != "text/html" or len(body) > MAX_BYTES:
                raise ValueError("Unexpected response format")
            if exact_url and response.url != url:
                raise ValueError("The reviewed source redirected to another URL")
            return body, response.headers.get_content_charset() or "utf8", "urllib"
    except HTTPError as error:
        if error.code != 403 or not public_client or error.url != url:
            raise
        body, charset = read_playwright_html(url)
        return body, charset, "public_web_client"


def lamont_history(plain, source, checked):
    reports = extract(plain, source, observed_at=checked)
    evacuations = [c for c in reports if c.key == "lamont:building" and c.action == "EVACUATE"]
    reopenings = [c for c in reports if c.key == "lamont:building" and c.action == "REOPEN"]
    if len(evacuations) != 1 or len(reopenings) != 1:
        return None
    closed, reopened = evacuations[0], reopenings[0]
    if not (closed.start is None and closed.end == reopened.start and reopened.start
            and closed.published_at == reopened.published_at and reopened.published_at
            and reopened.start < reopened.published_at <= checked):
        return None
    return {"source": source, "reopened_at": reopened.start.isoformat(),
            "published_at": reopened.published_at.isoformat(), "evacuation_start": None}


def check_source(source):
    checked = datetime.now(NY)
    source_id, url = source["id"], source["url"]
    public_client = PUBLIC_CLIENT_SOURCES.get(source_id) == url
    discovered_dpw = source.get("discovered_by_dpw") is True and dpw_news_article(url)
    try:
        body, char, method = fetch_source_html(
            url, exact_url=bool(discovered_dpw or source.get("reviewed_watch") or public_client or source_id in {HKS_POLICY_ID, WOODBERRY_SOURCE_ID}
                                or source_id in BRATTLE_SOURCES | {VISITOR_SOURCE_ID, "LAMONT_ACCESS"}
                                or widener_archive_source(url)),
            public_client=public_client,
        )
        completed = datetime.now(NY) if source.get("_capture_brattle") else None
        text = body.decode(char, errors="replace")
        fields = {}
        if source["id"] == "D01":
            calendar, calendar_days = posted_calendar(text, checked)
            claims = []
        elif source_id == HKS_POLICY_ID:
            fields["hks_access"] = parse_hks_policy(body, url)
            claims, calendar = [], None
        elif source_id == WOODBERRY_SOURCE_ID:
            if url != WOODBERRY_URL:
                raise ValueError("The Woodberry visitor conditions require the reviewed Harvard Library URL")
            check_woodberry_access(text)
            fields["woodberry_access"] = True
            claims, calendar = [], None
        elif source.get("project_updates"):
            narrative, claims, section_count, schedule_review = project_notices(text, source["url"], checked)
            if source["id"] == KIOSK_SOURCE_ID and any(not brattle_scope(
                claim.source, claim.target, claim.scope, claim.mode, claim.action
            ) for claim in claims):
                raise ValueError("The project update falls outside its reviewed crosswalk scope.")
            if source_id == KIOSK_SOURCE_ID and url == KIOSK_PROJECT_URL:
                fields["plaza_work_week"] = current_plaza_schedule(narrative, checked.date())
                if schedule_review:
                    fields["crosswalk_schedule_review"] = True
                    fields["crosswalk_disputed_windows"] = schedule_review.original
                    if not claims and not fields["plaza_work_week"]:
                        raise schedule_review
            calendar = None
        elif source.get("reviewed_watch") or source["id"] == VISITOR_SOURCE_ID or widener_archive_source(url):
            claims, calendar = [], None
        else:
            parser = PageText()
            parser.feed(text)
            plain = parser.text()
            if source["id"] == "E06":
                claims = reviewed_crosswalk_article(text, source["url"], checked)
            elif public_client and source_id == YARD_SCHEDULE_ID:
                fields["yard_gate_window"] = parse_yard_gate_window(plain)
                claims = []
            elif url == LAMONT_HISTORY_URL:
                fields["lamont_history"] = lamont_history(plain, url, checked)
                claims = []
            elif url == CELEBRATION_URL:
                fields["celebration_history"] = celebration_history(plain, checked)
                claims = []
            elif source.get("discovered") or source_id in {"E05", "LAMONT_ACCESS"}:
                claims = locally_applicable_claims(plain, source["url"], checked)
                fields["supplementary"] = supplementary(plain, url, source.get("published_on"))
                if discovered_dpw:
                    bound = discovered_crosswalk_article(text, source["url"], checked)
                    claims = [claim for claim in claims if claim.key != "crosswalks:crosswalk"] + bound
            else:
                claims = extract(plain, source["url"], observed_at=checked)
            calendar = None
        row = {**source, "checked_at": checked, "status": "FETCHED",
               "hash": sha256(body).hexdigest(), "claims": claims, "calendar": calendar, **fields}
        if public_client:
            row["retrieval_method"] = method
        if source["id"] == "D01":
            row["calendar_days"] = calendar_days
        if source.get("project_updates"):
            row["section_count"] = section_count
        if source["id"] == VISITOR_SOURCE_ID:
            parser = PageText()
            parser.feed(text)
            row["visit_public_window"] = parse_visit_period(parser.text())
        if source.get("_capture_brattle") and any(reviewed_claim(claim) for claim in claims):
            row[RESPONSE_BYTES] = body, char, completed
        return row
    except CrosswalkScheduleReview as error:
        return {**source, "checked_at": checked, "status": CROSSWALK_REVIEW_REQUIRED, "error": str(error),
                "hash": sha256(body).hexdigest(), "crosswalk_schedule_review": True,
                "crosswalk_disputed_windows": error.original}
    except (ValueError, OSError, LookupError) as error:
        return {**source, "checked_at": checked, "status": "UNAVAILABLE", "error": str(error)}


class RequestBindings:
    """Resolve one clicked position independently on each immutable routing graph."""

    def __init__(self, data, native, surveyed):
        def point():
            return float(data["x"]), float(data["y"])

        self.street = cache(lambda: native.bind(*point()))
        self.campus = cache(lambda: surveyed.bind_local(*point())) if surveyed is not None else None


class LiveNavigation:
    def __init__(self, poll_seconds=300, notice_folder=None, campus_sources=None, yard_review_path=DEFAULT_POLICY,
                 crosswalk_network=None, notice_state_path=None, jfk_network=None, yard_connector=None,
                 reviewed_footway=None, reviewed_replay=False, moving_origin=False, reuse_start_binding=True,
                 early_kiosk_route=False, jfk_detour=None, jfk_eliot_crossing=None, weekly_minutes=False,
                 early_closed_calendar=True, east_river=None, quincy_approach=None, hks_campus=None, hks_join=None,
                 church_approach=None):
        graph = load_reviewed_graph(crosswalk_network) if crosswalk_network else None
        if jfk_network:
            if graph is None:
                raise ValueError("The JFK approaches require the reviewed Brattle walking graph")
            graph = extend_jfk(graph, jfk_network)
        if jfk_detour:
            if not jfk_network:
                raise ValueError("The detour links require the reviewed JFK walks")
            graph = extend_links(graph, json.loads(jfk_detour.read_bytes()))
        if jfk_eliot_crossing:
            if not jfk_detour:
                raise ValueError("The Eliot House crossing requires the reviewed JFK detour graph")
            graph = extend_links(graph, json.loads(jfk_eliot_crossing.read_bytes()), eliot=True)
        if east_river:
            if not jfk_eliot_crossing:
                raise ValueError("The east river path requires the reviewed JFK graph")
            graph = load_east_river(graph, east_river)
        if quincy_approach:
            if not (crosswalk_network and campus_sources and yard_connector):
                raise ValueError("The Quincy approach requires the reviewed street and Yard graphs")
            graph = load_quincy_approach(graph, quincy_approach)
        if church_approach:
            if not crosswalk_network:
                raise ValueError("The Church approach requires the reviewed Brattle walking graph")
            graph = load_church_approach(graph, church_approach)
        self.nav = Navigation(graph)
        self.hks_approach = HKSApproach(hks_campus) if hks_campus else None
        if hks_join and not self.hks_approach:
            raise ValueError("The HKS street join needs the independently reviewed campus pathway")
        self.hks_join = HKSJoin(hks_join, self.nav.graph, self.hks_approach) if hks_join else None
        map_labels = {"widener": "Mass. Ave.", "lamont": "Automatic", "houghton": "East"}
        self.entrance_map = {
            building: [{"node": entrance["map_object"], "label": entrance["label"], "point": entrance["point"],
                        "map_label": map_labels[building], "source": entrance["source"],
                        "location_kind": "publisher_reference"}]
            for building, entrance in OFFICIAL_ENTRANCE_LOCATIONS.items()
        }
        alternate = LAMONT_STANDARD_ENTRANCE
        self.entrance_map["lamont"].append({
            "node": LAMONT_STANDARD, "label": alternate["label"], "point": alternate["point"],
            "map_label": "Standard", "source": alternate["source"], "location_kind": "publisher_reference",
            "harvard_id": True, "step_free_unverified": True,
        })
        if WIDENER_MAIN in self.nav.graph.positions:
            entrance = self.nav.entrances[WIDENER_MAIN]
            self.entrance_map[entrance.building].insert(0, {
                "node": entrance.node, "label": "Widener north entrance", "point": self.nav.graph.positions[entrance.node],
                "map_label": "North", "source": f"https://www.openstreetmap.org/node/{entrance.node}",
                "location_kind": "mapped_door",
                "harvard_id": entrance.access == "harvard_id",
                "mapped_steps": any(self.nav.graph.arcs[i].stairs for i in self.nav.door_closure_arcs(entrance.node)),
            })
        self.frontage_arcs = getattr(self.nav.graph, "jfk_frontage_arcs", frozenset())
        self.walkway_choice = ({"id": WALKWAY, "permit_id": PERMIT_ID, "label": "48 JFK Street sidewalk",
                                "native_arc_ids": sorted(self.frontage_arcs),
                                "segments": [[self.nav.graph.positions[n] for n in pair] for pair in FRONTAGE_PAIRS]}
                               if self.frontage_arcs else None)
        east_side = eliot_house_choice(self.nav.graph)
        self.walkway_choices = {choice["id"]: choice for choice in (self.walkway_choice, east_side) if choice}
        self.reuse_start_binding = reuse_start_binding
        self.early_kiosk_route = early_kiosk_route
        self.reviewed_footway = load_reviewed_footway(reviewed_footway, self.nav.graph, replay=reviewed_replay)
        self.reviewed_replay = reviewed_replay
        self.theatre_bounds = self.nav.theatre.bounds
        crosswalk_bounds = [self.nav.graph.segments[edge].bounds for edge in self.nav.brattle_arcs]
        self.brattle_bounds = (min(b[0] for b in crosswalk_bounds), min(b[1] for b in crosswalk_bounds),
                               max(b[2] for b in crosswalk_bounds), max(b[3] for b in crosswalk_bounds)) if crosswalk_bounds else None
        self.poll_seconds = poll_seconds
        self.lock = Lock()
        self.rows = ()
        self.pending_kiosk_rows = None
        self.early_closed_calendar = early_closed_calendar
        self.pending_calendar_row = None
        self.regional_latest = None
        self.regional_last_known = None
        self.house_advisory = None
        self.sidewalk_permits = None
        self.weekly_minutes = {"source": WEEKLY_INDEX, "status": "CHECKING"} if weekly_minutes else None
        self.last_good = {}
        self.verified_releases = {}
        self.discovery_attempts = {}
        self.notice_folder = notice_folder
        self.local_receipts = {}
        if yard_connector is not None and not campus_sources:
            raise ValueError("The Yard walking link needs the reviewed campus geometry")
        self.surveyed = (SurveyedApproach(campus_sources, self.nav.graph, yard_connector, moving_origin=moving_origin)
                         if campus_sources else None)
        self.wadsworth_gate = reviewed_wadsworth(self.nav.graph, self.surveyed.yard_area) if self.surveyed else None
        self.johnston_gate = reviewed_johnston(self.nav.graph, self.surveyed.yard_area) if self.surveyed else None
        self.widener_north_join = (reviewed_morgan_interior(self.surveyed)
                                   if self.surveyed and (east_river or self.johnston_gate) else None)
        self.yard_review = ReviewedYardStore(yard_review_path)
        self.notice_state = (NoticeState(notice_state_path, capture_brattle=bool(self.nav.brattle_arcs))
                             if notice_state_path is not None else None)
        self.notice_state_error = False
        if self.notice_state:
            try:
                self.last_good, self.verified_releases = self.notice_state.initialize()
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                self.notice_state_error = True
        self.sources = [s for s in json.loads(MANIFEST.read_bytes())
                        if s["id"] in {"D01", "E05", "E06", "E08", "E01", "LAMONT_ACCESS"} or s.get("project_updates")]
        self.sources.append({"id": VISITOR_SOURCE_ID, "url": VISITOR_URL, "title": "Harvard Yard public access"})
        if self.surveyed:
            self.sources.append({"id": WOODBERRY_SOURCE_ID, "url": WOODBERRY_URL, "title": WOODBERRY_LABEL + " visitor access"})
        if self.hks_approach:
            self.sources.append({"id": HKS_POLICY_ID, "url": HKS_POLICY_URL, "title": "HKS building access"})
        if not self.reviewed_replay:
            urls = sorted({entry.url for entry in self.reviewed_footway})
            self.sources.extend({"id": reviewed_watch_id(url),
                                 "url": url, "reviewed_watch": True, "title": "Reviewed footway notice"}
                                for url in urls)

    @property
    def yard_policy(self):
        return self.yard_review.load()

    def start(self):
        Thread(target=self.loop, name="harvard-sources", daemon=True).start()
        Thread(target=self.regional_loop, name="massdot-advisory", daemon=True).start()
        Thread(target=self.house_advisory_loop, name="harvard-eliot-house-advisory", daemon=True).start()
        Thread(target=self.permit_loop, name="cambridge-sidewalk-permits", daemon=True).start()
        if self.weekly_minutes is not None:
            Thread(target=self.weekly_minutes_loop, name="cambridge-weekly-minutes", daemon=True).start()

    def weekly_minutes_loop(self):
        import time
        while True:
            self.refresh_weekly_minutes()
            time.sleep(max(3600, self.poll_seconds))

    def refresh_weekly_minutes(self):
        row = checked_weekly_minutes()
        with self.lock:
            self.weekly_minutes = row
        return row

    def permit_loop(self):
        import time
        while True:
            self.refresh_sidewalk_permits()
            time.sleep(PERMIT_POLL_SECONDS)

    def refresh_sidewalk_permits(self):
        row = fetch_permits()
        with self.lock:
            self.sidewalk_permits = row
        return row

    def regional_loop(self):
        import time
        while True:
            self.refresh_regional_advisory()
            time.sleep(self.poll_seconds)

    def refresh_regional_advisory(self):
        row = fetch_advisory()
        with self.lock:
            self.regional_latest = row
            if row["status"] == "PARSED":
                self.regional_last_known = row

    def house_advisory_loop(self):
        import time
        while True:
            self.refresh_house_advisory()
            time.sleep(self.poll_seconds)

    def refresh_house_advisory(self):
        row = fetch_house_advisory()
        with self.lock:
            self.house_advisory = row
        return row

    def loop(self):
        import time
        while True:
            self.refresh()
            time.sleep(self.poll_seconds)

    def refresh(self, *, workers=SOURCE_WORKERS, overlap_discovery=True, early_kiosk_route=None,
                early_active_crosswalk=True):
        if early_kiosk_route is None:
            early_kiosk_route = self.early_kiosk_route
        with ThreadPoolExecutor(max_workers=workers) as pool:
            capture = bool(self.notice_state and self.notice_state.capture_brattle)
            fixed = [pool.submit(check_source, {**source, "_capture_brattle": True} if capture else source)
                     for source in self.sources]
            discoveries = [pool.submit(discover, index) for index in INDEXES] if overlap_discovery else None
            if self.early_closed_calendar and self.notice_state and not self.rows:
                calendar = next((task for source, task in zip(self.sources, fixed, strict=True) if source["id"] == "D01"), None)
                if calendar and (row := calendar.result()).get("calendar") and row["status"] == "FETCHED":
                    with self.lock:
                        if not self.rows:
                            self.pending_calendar_row = row
            rows = self.fixed_rows(fixed, early_kiosk_route)
            with self.lock:
                now = datetime.now(NY).timestamp()
                fresh_after = now - (self.poll_seconds * 2 + 30)
                first_pass = not self.rows or not any(recent_routing_source(row, fresh_after, now)
                                                      for row in self.last_good.values())
            if first_pass:
                self.accept_refresh(rows)
            elif early_active_crosswalk and self.nav.brattle_arcs:
                observed = datetime.now(NY)
                new_restrictions = tuple(row for row in rows if active_brattle_source(row, observed))
                if new_restrictions:
                    self.accept_refresh(new_restrictions, early_brattle_at=observed)
            found = ([task.result() for task in discoveries] if discoveries is not None else
                     list(pool.map(discover, INDEXES)))
            known = {item["url"].split("?")[0] for item in self.sources}
            queued = {}
            with self.lock:
                watched = [row for row in self.last_good.values()
                           if row.get("discovered") and watched_evidence(row)]
            for row in watched:
                queued[row["url"]] = {key: row[key] for key in ("id", "url", "title", "discovered")}
                if row.get("discovered_by_dpw") is True:
                    queued[row["url"]]["discovered_by_dpw"] = True
            listed = {}
            dpw_urls = set()
            for index_row, items in found:
                for url,title in items:
                    if url not in known:
                        listed.setdefault(url, title)
                        if ((index_row["id"], index_row["url"]) == DPW_INDEX and index_row["status"] == "FETCHED"
                                and dpw_news_article(url)):
                            dpw_urls.add(url)
            due = sorted((url for url in listed if url not in queued),
                         key=lambda url: (url in self.discovery_attempts, self.discovery_attempts.get(url)))
            for url in due[:6]:
                queued[url] = {"id":discovered_notice_id(url), "url":url,"title":listed[url],"discovered":True}
            for url in queued.keys() & dpw_urls:
                queued[url]["discovered_by_dpw"] = True
            news = tuple(pool.map(check_source, ({**source, "_capture_brattle": True} if capture else source
                                                  for source in queued.values())))
            self.discovery_attempts = {url: checked for url, checked in self.discovery_attempts.items() if url in listed}
            self.discovery_attempts.update({row["url"]: row["checked_at"] for row in news if row["url"] in listed})
        self.accept_refresh((*rows,*(row for row,_ in found),*news))

    def fixed_rows(self, tasks, early_kiosk_route):
        kiosk = next((i for i, source in enumerate(self.sources) if source["id"] == KIOSK_SOURCE_ID
                      and source.get("project_updates")), None)
        if not early_kiosk_route or kiosk is None or not self.notice_state or not self.nav.brattle_arcs:
            return tuple(task.result() for task in tasks)
        others = tuple(task.result() for i, task in enumerate(tasks) if i != kiosk)
        with self.lock:
            if not tasks[kiosk].done():
                self.pending_kiosk_rows = others
        try:
            return (*others[:kiosk], tasks[kiosk].result(), *others[kiosk:])
        finally:
            with self.lock:
                self.pending_kiosk_rows = None

    def accept_refresh(self, rows, *, early_brattle_at=None):
        batch = tuple(rows)

        def merge(last_good, releases):
            if early_brattle_at is None:
                return reconcile_rows(batch, last_good, releases)
            additions = additive_brattle_sources(batch, last_good, releases, early_brattle_at)
            return reconcile_rows(additions, last_good, releases) if additions else ((), last_good, releases)

        with self.lock:
            try:
                if self.notice_state:
                    checked, self.last_good, self.verified_releases = self.notice_state.merge(merge)
                else:
                    checked, self.last_good, self.verified_releases = merge(self.last_good, self.verified_releases)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                if not self.notice_state:
                    raise
                self.notice_state_error = True
                self.pending_calendar_row = None
                return
            self.notice_state_error = False
            if any(RESPONSE_BYTES in row for row in checked):
                checked = tuple({key: value for key, value in row.items() if key != RESPONSE_BYTES} for row in checked)
                self.last_good = {key: {name: value for name, value in row.items() if name != RESPONSE_BYTES}
                                  if RESPONSE_BYTES in row else row for key, row in self.last_good.items()}
            if early_brattle_at is None:
                self.rows = checked
                self.pending_calendar_row = None
            elif checked:
                updated = {row["id"]: row for row in self.rows}
                updated.update((row["id"], row) for row in checked)
                self.rows = tuple(updated.values())

    def locally_verified(self):
        """Read new official notice copies placed by the local operator.

        Imported evidence is shown as an operator-supplied copy. Claims still
        require temporal and map verification before applying a route change.
        """
        if self.notice_folder is None:
            return ()
        if not self.notice_folder.is_dir():
            return ()
        for path in sorted(self.notice_folder.glob("*.json")):
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                blob = path.read_bytes()
                if len(blob) > 1_000_000:
                    continue
                key = sha256(blob).hexdigest()
                if key in self.local_receipts:
                    continue
                record = json.loads(blob)
                url = urlsplit(record["url"])
                host = url.hostname or ""
                official = any(host == domain or host.endswith("." + domain)
                               for domain in ("harvard.edu", "cambridgema.gov"))
                if url.scheme != "https" or not official or url.username or url.password:
                    continue
                text = record["text"]
                checked = datetime.fromisoformat(record["observed_at"])
                if checked.tzinfo is None or not isinstance(text, str):
                    continue
                now = datetime.now(NY)
                if checked > now + timedelta(minutes=1):
                    continue
                claims = locally_applicable_claims(text, record["url"], checked)
                row = {"id": "operator-copy", "url": record["url"], "checked_at": checked,
                       "status": "OPERATOR_COPY", "claims": claims,
                       "supplementary": supplementary(text, record["url"], record.get("published_on"))}
                self.local_receipts[key] = row
            except (ValueError, OSError, TypeError, KeyError):
                continue
        return tuple(self.local_receipts.values())

    def read_sources(self):
        with self.lock:
            previous = dict(self.last_good)
            releases = dict(self.verified_releases)
            copies = self.locally_verified()
            state_error = self.notice_state_error
            archive_warning = bool(self.notice_state and self.notice_state.archive_warning)
            if self.notice_state:
                try:
                    stored_rows, stored_releases = self.notice_state.read_latest()
                    previous = {**stored_rows, **({"D01": previous["D01"]} if "D01" in previous else {})}
                    releases = stored_releases
                except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                    state_error = True
            return SourceSnapshot(self.rows, previous, releases, copies, self.yard_policy, state_error,
                                  archive_warning, self.pending_kiosk_rows, self.pending_calendar_row,
                                  self.regional_latest, self.regional_last_known, self.sidewalk_permits,
                                  self.weekly_minutes, self.house_advisory)

    def snapshot(self, now=None, *, preview_kiosk=False):
        return self.evaluate_sources(self.read_sources(), now or datetime.now(NY), preview_kiosk=preview_kiosk)

    def evaluate_sources(self, sources, now, *, preview_kiosk=False, include_route_revisions=True,
                         arrival_access_only=False):
        rows, previous, releases = sources.rows, sources.saved, sources.releases
        state_error = sources.state_error
        if preview_kiosk:
            # This comparison must never release a persisted restriction.
            prior = previous.get(KIOSK_SOURCE_ID, {})
            if sources.pending_kiosk is None or state_error or prior.get("claims") or prior.get("retained_claims"):
                return None
            rows, previous, releases = reconcile_rows(sources.pending_kiosk, previous, releases)
        observed_now = now.timestamp()
        fresh_after = observed_now - (self.poll_seconds * 2 + 30)
        usable = [
            row for row in rows if recent_routing_source(row, fresh_after, observed_now)
            and (row["id"] not in previous or row["checked_at"].timestamp() >= previous[row["id"]]["checked_at"].timestamp())
        ]
        recent_saved = any(recent_routing_source(row, fresh_after, observed_now) for row in previous.values())
        startup_pending = bool(self.notice_state and not usable and not recent_saved)

        resumptions = {}

        def temporarily_withheld(claim):
            ends = active_release_ends(releases.get(restriction_version(claim), {}), now)
            if ends and None not in ends:
                resume = max(ends)
                if (claim.end is None or resume < claim.end) and resume <= now + timedelta(hours=6):
                    resumptions[restriction_version(claim)] = replace(
                        claim, start=resume, phase="restriction_resumes_after_temporary_reopening"
                    )
            return bool(ends)

        claims = [c for row in usable for c in row["claims"]
                  if not widener_archive_source(c.source) and not temporarily_withheld(c)]
        claims.extend(c for row in sources.copies if row["checked_at"] <= now
                      for c in row["claims"] if not widener_archive_source(c.source))
        fresh_ids = {row["id"] for row in usable}
        stale_claims = []
        for key, row in previous.items():
            if (key == "D01" or row.get("url") == CELEBRATION_URL or widener_archive_source(row.get("url"))
                    or row["checked_at"].timestamp() > observed_now):
                continue
            if key in fresh_ids:
                # An otherwise fresh pre-end read cannot confirm a crossing or Lamont door was released.
                ended_restrictions = ((row["checked_at"], claim) for claim in tracked_restrictions(row)
                                      if claim.end is not None and claim.end <= now
                                      and ((claim.target == "lamont" and claim.key in DOOR_TARGETS)
                                           or claim.key == LAMONT_SHARED_APPROACH or brattle_scope(
                                               claim.source, claim.target, claim.scope, claim.mode, claim.action)))
                stale = (*row.get("retained_claims", ()), *ended_restrictions)
            else:
                stale = watched_evidence(row)
            for checked, claim in stale:
                if pending_gate_restriction(claim):
                    stale_claims.append(claim)
                    continue
                if temporarily_withheld(claim):
                    continue
                if claim.start <= now + timedelta(hours=6) and (claim.end is None or now < claim.end):
                    stale_claims.append(claim)
                elif claim.end is not None and checked < claim.end <= now:
                    # A failed refresh must not turn a scheduled ending into a verified release.
                    stale_claims.append(replace(claim, end=None, phase="stale_pending_release"))
        claims.extend(stale_claims)
        state = self.nav.state(claims, now)
        notice_closed_buildings = state.closed_buildings
        if stale_claims:
            state = replace(state, uncertain=state.uncertain + ("An applicable notice could not be refreshed.",))
        schedule = dict.fromkeys(BUILDINGS, "UNKNOWN")
        calendar_closing_at = {}
        calendar_next_open_at = {}
        published = next((PublishedHours.from_row(row) for row in usable if row["id"] == "D01"), None)
        # Pending calendar closure previews use the complete evaluation below.
        access_only = arrival_access_only and not (
            startup_pending and not state_error and published is None and sources.pending_calendar
        )
        if published:
            for key in BUILDINGS:
                current, closes = published.at(key, now)
                schedule[key] = current
                if not access_only:
                    if closes:
                        calendar_closing_at[key] = closes.isoformat()
                    elif current == "SCHEDULED_CLOSED" and (next_open := published.next_open(key, now)):
                        calendar_next_open_at[key] = next_open.isoformat()
        calendar_closed = frozenset(key for key, status in schedule.items() if status == "SCHEDULED_CLOSED")
        state = replace(state, closed_buildings=state.closed_buildings | calendar_closed,
                        calendar_only=calendar_closed - state.closed_buildings, library_hours=published)
        if access_only:
            # The route was already checked against path and gate windows.
            # The arrival caller reads building/door access and the posted schedule.
            return state, {"schedule": schedule}

        regional = advisory_view(sources.regional_latest, sources.regional_last_known, now, self.poll_seconds * 2 + 30)
        house = house_advisory_view(sources.house_advisory, now, self.poll_seconds * 2 + 30)
        permits = permit_view(sources.permits, now)
        reported = {row["id"]: row for row in rows}
        for key, row in previous.items():
            live = reported.get(key)
            in_review = any(c.observed_at <= now and c.active(now) for c in row.get("crosswalk_disputed_windows", ()))
            if (key != "D01" and row.get("url") and (row["claims"] or in_review) and row["checked_at"].timestamp() <= observed_now
                    and (live is None or live["checked_at"].timestamp() < row["checked_at"].timestamp())):
                reported[key] = {**row, "status": "RECOVERED_NOTICE", "crosswalk_schedule_review": in_review}
            elif live is not None and in_review:
                reported[key] = {**live, "crosswalk_schedule_review": True}
        summaries = [{k: str(v.isoformat() if k == "checked_at" else v) for k, v in row.items()
                      if k in {"id", "url", "checked_at", "status", "error", "title", "article_count", "section_count",
                               "crosswalk_schedule_review"} and (k != "crosswalk_schedule_review" or v)}
                     for row in (*reported.values(), *sources.copies)]
        upcoming = [encode_claim(c) for c in claims if c.start is not None and now < c.start <= now+timedelta(hours=6)]
        upcoming.extend(encode_claim(c) for c in resumptions.values())
        pending_gates = [encode_claim(c) for c in claims if pending_gate_restriction(c)]
        # These original windows identify where an unresolved revision matters. They never close an arc.
        crossing_reviews = [encode_claim(replace(c, phase="schedule_review"))
                            for row in previous.values()
                            for c in row.get("crosswalk_disputed_windows", ())
                            if c.observed_at is not None and c.observed_at <= now and c.active(now)
                            and brattle_scope(c.source, c.target, c.scope, c.mode, c.action)]
        policy = sources.policy
        yard = policy.view(now) if policy else None
        visitor_check = gate_source_check = None
        if yard:
            visitor_check = visitor_evidence(policy, previous.get(VISITOR_SOURCE_ID), reported.get(VISITOR_SOURCE_ID),
                                            now, fresh_after)
            known_gate, latest_gate = previous.get(YARD_SCHEDULE_ID), reported.get(YARD_SCHEDULE_ID)
            if ((known_gate and "yard_gate_window" in known_gate)
                    or (latest_gate and latest_gate.get("url") == YARD_SCHEDULE_URL)):
                gate_source_check = yard_gate_evidence(policy, known_gate, latest_gate, now, fresh_after)
            if gate_source_check and gate_source_check["status"] == "REVIEW_REQUIRED":
                yard["public_access_posted"] = False
                yard["entry_markers"] = []
                yard.pop("entry_restrictions", None)
            elif visitor_check["status"] == "REVIEW_REQUIRED":
                yard["public_access_posted"] = False
        if yard and self.surveyed:
            yard["map_position"] = self.surveyed.gate_location
            yard["mapped_connections"] = ["Solomon"] + (["Morgan"] if self.surveyed.morgan_gate else [])
            if self.wadsworth_gate:
                yard["mapped_connections"].append("Wadsworth")
            if self.johnston_gate:
                yard["mapped_connections"].append("Johnston")
        events = [encode_claim(c) for c in state.events]
        automatic_crossings = state.closed_arcs & self.nav.brattle_arcs
        crossing_notices = [notice for event, notice in zip(state.events, events, strict=True)
                            if brattle_scope(event.source, event.target, event.scope, event.mode, event.action)]
        eligible = tuple(entry for entry in self.reviewed_footway if self.reviewed_replay or entry.reviewed_at <= now)
        active_reviewed = tuple(entry for entry in eligible if entry.mask.start <= now < entry.mask.end)
        pending_reviewed = tuple(entry for entry in eligible if not self.reviewed_replay and entry.mask.end <= now and
                                 not self.reviewed_window_end_seen(entry, previous.get(reviewed_watch_id(entry.url)), now))
        if eligible:
            held_edges = frozenset(edge for entry in pending_reviewed for edge in entry.mask.affected_arcs)
            state = replace(state, closed_arcs=compose_footway_masks(
                self.nav.graph, (entry.mask for entry in eligible), now, other_closed=state.closed_arcs | held_edges))
            events.extend(entry.event() for entry in active_reviewed)
            events.extend({**entry.event(), "phase": "stale_pending_release"} for entry in pending_reviewed)
            upcoming.extend(entry.event() for entry in eligible if now < entry.mask.start <= now + timedelta(hours=6))
        active_revision = event_revision_rows(events, fold_brattle=bool(automatic_crossings))
        future_revision = [sorted(set(state.uncertain)), event_revision_rows(upcoming), event_revision_rows(pending_gates), yard]
        if crossing_reviews:
            future_revision.append(event_revision_rows(crossing_reviews))
        revision_data = [schedule, calendar_closing_at, calendar_next_open_at, active_revision,
                         sorted(state.closed_buildings), *future_revision]
        lamont_directions = event_revision_rows([encode_claim(claim) for claim in state.lamont_standard_directives])
        if lamont_directions:
            revision_data.append(lamont_directions)
        revision_suffix = []
        if state_error:
            revision_suffix.append("notice_state_unavailable")
        elif startup_pending:
            revision_suffix.append("notice_refresh_pending")
        revision = sha256(json.dumps(revision_data + revision_suffix, sort_keys=True).encode()).hexdigest()
        if include_route_revisions:
            # Use the common rules before folding calendar-derived building closures into them.
            shared = [active_revision, sorted(notice_closed_buildings), *future_revision, *revision_suffix]
            shared_revision = sha256(json.dumps(shared, sort_keys=True).encode()).hexdigest()
        if visitor_check is not None:
            yard["public_source_check"] = visitor_check
        if gate_source_check is not None:
            yard["gate_source_check"] = gate_source_check
        areas = []
        if state.active_candidate_area:
            areas.append({"label": "Tercentenary Theatre · boundary to verify",
                          "coordinates": list(self.nav.theatre.exterior.coords)})
        closed_crossings = {}
        for edge in sorted(automatic_crossings):
            closed_crossings.setdefault(self.nav.graph.arcs[edge].way, []).append(edge)
        walk_lines = getattr(self.nav.graph, "reviewed_visual_walks", {})
        restriction_lines = [
            {"label": "Brattle Street crosswalk closure", "coordinates": [self.nav.graph.positions[n] for n in walk_lines[way]],
             "native_arc_ids": closed_crossings[way], "notices": crossing_notices}
            for way in sorted(closed_crossings)
        ]
        for entry in (*active_reviewed, *pending_reviewed):
            segments = {}
            for index in sorted(entry.mask.affected_arcs):
                arc = self.nav.graph.arcs[index]
                segments.setdefault((arc.way, *sorted((arc.start, arc.end))), []).append(index)
            event = entry.event()
            if entry in pending_reviewed:
                event["phase"] = "stale_pending_release"
            restriction_lines.extend(
                {"label": entry.label, "coordinates": [self.nav.graph.positions[a], self.nav.graph.positions[b]],
                 "native_arc_ids": ids, "notices": [event]}
                for (_, a, b), ids in segments.items()
            )
        notes = published_items((*usable, *(row for row in sources.copies
            if fresh_after < row["checked_at"].timestamp() <= observed_now)), now)
        status = {"timezone": "America/New_York", "evaluated_at": now.isoformat(), "schedule": schedule,
                  "supplementary": notes,
                  "calendar_closing_at": calendar_closing_at, "calendar_next_open_at": calendar_next_open_at,
                  "calendar_checked_at": published.observed_at.isoformat() if published else None, "sources": summaries,
                  "revision": revision, "events": events,
                  "candidate_areas": areas, "upcoming": upcoming, "pending_gates": pending_gates,
                  "restriction_lines": restriction_lines, "yard_access": yard, "regional_advisory": regional,
                  "eliot_house_advisory": house, "sidewalk_permits": permits, "walkway_choice": self.walkway_choice,
                  "walkway_choices": self.walkway_choices}
        if sources.weekly_minutes is not None:
            status["weekly_minutes"] = sources.weekly_minutes
        if crossing_reviews:
            status["crosswalk_schedule_reviews"] = crossing_reviews
        historical = reported.get(LAMONT_HISTORY_ID)
        if (historical and historical["status"] in ACCEPTED_NOTICE_STATES and historical.get("lamont_history")
                and historical["checked_at"] <= now):
            status["lamont_access_history"] = historical["lamont_history"]
        celebration = reported.get(CELEBRATION_ID)
        if (celebration and celebration["status"] in ACCEPTED_NOTICE_STATES
                and celebration.get("celebration_history") and celebration["checked_at"] <= now):
            status["celebration_history"] = celebration["celebration_history"]
        if self.notice_state:
            status["notice_state_unavailable"] = state_error
            status["notice_refresh_pending"] = startup_pending
            if sources.archive_warning:
                status["publisher_archive_warning"] = True
        if self.early_kiosk_route:
            status["route_scope_trial_enabled"] = True
        route_hours = published
        pending_calendar = sources.pending_calendar
        if (startup_pending and not state_error and published is None and pending_calendar and
                recent_routing_source(pending_calendar, fresh_after, observed_now)):
            preview = PublishedHours.from_row(pending_calendar)
            closed = {key: "SCHEDULED_CLOSED" for key in BUILDINGS if preview.at(key, now)[0] == "SCHEDULED_CLOSED"}
            if closed:
                status["schedule"] = {**schedule, **closed}
                status["calendar_next_open_at"] = {key: opening.isoformat() for key in closed
                                                   if (opening := preview.next_open(key, now))}
                status["calendar_checked_at"] = preview.observed_at.isoformat()
                status["sources"] = [*summaries, {"id": "D01", "url": HOURS_URL, "status": "FETCHED",
                                                  "checked_at": status["calendar_checked_at"]}]
                status["calendar_closure_preview"] = True
                route_hours = preview
        status["entrance_options"] = self.entrance_options(state, status)
        if self.surveyed:
            status[WOODBERRY] = woodberry_view(rows, route_hours, now, timedelta(seconds=self.poll_seconds * 2 + 30))
        if plaza := self.plaza_construction(reported.get(KIOSK_SOURCE_ID), now, fresh_after):
            status["plaza_construction"] = plaza
        if self.hks_approach:
            row = self.hks_policy_row(rows, now)
            if row:
                policy = row["hks_access"]
                status["hks_access"] = {**self.hks_approach.access_view(policy, now, "unknown"),
                                        "checked_at": row["checked_at"].isoformat()}
            else:
                status["hks_access"] = {"assessment": "SOURCE_UNAVAILABLE", "policy_url": HKS_POLICY_URL}
        if include_route_revisions:
            revisions = dict.fromkeys((YARD_ENTRY, *GATE_TARGETS.values()), shared_revision)
            for target in BUILDINGS:
                target_calendar = [status["schedule"][target], status["calendar_closing_at"].get(target),
                                   status["calendar_next_open_at"].get(target),
                                   route_hours.routing_signature(target) if route_hours else None]
                data = [shared_revision, target, status.get("calendar_closure_preview", False), target_calendar]
                if target == "lamont" and lamont_directions:
                    data.append(lamont_directions)
                revisions[target] = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            if room := status.get(WOODBERRY):
                data = [revisions["lamont"], room["policy_confirmed"], room["schedule"], room["calendar_closing_at"],
                        route_hours.routing_signature(WOODBERRY) if route_hours else None]
                revisions[WOODBERRY] = sha256(json.dumps(data).encode()).hexdigest()
            if self.hks_approach:
                hks_revision = [shared_revision, "HKS_UNAVAILABLE"]
                if row:
                    hks_revision = [shared_revision, row["hash"], policy.view(now, "harvard_id").get("alternative"),
                                    policy.starts <= now.astimezone(NY).date() < policy.ends_exclusive]
                revisions[WEXNER] = sha256(json.dumps(hks_revision, sort_keys=True).encode()).hexdigest()
            status["route_revisions"] = revisions
        return state, status

    def hks_policy_row(self, rows, now):
        fresh = now - timedelta(seconds=self.poll_seconds * 2 + 30)
        return next((row for row in rows if row["id"] == HKS_POLICY_ID and row["url"] == HKS_POLICY_URL
                     and row["status"] == "FETCHED"
                     and fresh <= row["checked_at"] <= now and row.get("hks_access")), None)

    def plan_hks(self, data, sources, state, status, now, avoid):
        if not self.hks_approach or avoid is not None:
            raise ValueError("The HKS approach or requested sidewalk preference is unavailable")
        identity = data["identity"]
        if identity not in YARD_ACCESS_PROFILES:
            raise ValueError("Unknown walking identity")
        base = {"building": WEXNER, "source_status": status}
        row = self.hks_policy_row(sources.rows, now)
        if row is None:
            return {**base, "status": "NOTICE_REFRESH_PENDING",
                    "reason": "Waiting for the current Harvard Kennedy School entrance notice."}
        if status.get("notice_state_unavailable"):
            return {**base, "status": "NOTICE_STATE_UNAVAILABLE", "reason": "Saved walking restrictions could not be checked."}
        if data.get("step_free") is True:
            return {**base, "status": "UNKNOWN_CONNECTION",
                    "reason": "Harvard maps this walkway as accessible. Step-free access during the published restriction remains unverified."}
        x, y = float(data["x"]), float(data["y"])
        route = self.hks_approach.route(x, y)
        joined = self.hks_join.route(x, y, state.closed_arcs) if route is None and self.hks_join else None
        if joined:
            points, meters = joined.points, joined.meters
            street_edges = joined.street_edges
            local_points = points[joined.local_start_index:]
        elif route:
            points, meters = route
            street_edges = ()
            local_points = points
        else:
            on_join_map = self.hks_join and self.nav.graph.bind(x, y)
            if on_join_map:
                return {**base, "status": "NO_LEGAL_ROUTE",
                        "reason": "No reviewed street route reaches the HKS walkway from this map point."}
            return {**base, "status": "UNKNOWN_START",
                    "reason": "Select a point on the marked Harvard Kennedy School walkway from Eliot Street."}
        arrival = now + timedelta(seconds=meters / WALKING_METRES_PER_SECOND)
        policy = row["hks_access"]
        access = self.hks_approach.access_view(policy, arrival, identity)
        alternative = access.get("alternative", {})
        access_status = alternative.get("status")
        if access_status not in {"PUBLISHED_HUID_WINDOW", "CHECK_IN_REQUIRED"}:
            reason = ("The published HKS access period has ended or has yet to begin."
                      if not alternative else
                      "Wexner is outside its published Harvard ID access hours at arrival."
                      if access_status == "HUID_WINDOW_CLOSED" else
                      "Select your access profile so the published Wexner entrance rules can be checked.")
            return {**base, "status": "GATE_ACCESS_UNCERTAIN", "reason": reason, "hks_access": access}
        geometry = LineString(local_points) if len(local_points) > 1 else Point(local_points[0])
        for line in status["restriction_lines"]:
            if geometry.intersects(LineString(line["coordinates"])):
                return {**base, "status": "NO_LEGAL_ROUTE", "reason": "A checked walking restriction meets this approach.",
                        "events": line["notices"]}
        conflict, recheck = self.upcoming_route_check(points, status["upcoming"], now,
                                                     native_arcs=street_edges if joined else None)
        if conflict:
            return {**base, "status": "RESTRICTION_DURING_WALK",
                    "reason": "A planned restriction may affect this approach.", "events": [conflict]}
        end = datetime.combine(policy.ends_exclusive, datetime.min.time(), tzinfo=NY)
        if identity == "harvard_id":
            close = datetime.combine(arrival.astimezone(NY).date(), policy.huid_closes, tzinfo=NY)
            end = min(end, close)
        if recheck is not None:
            end = min(end, recheck)
        message = "Harvard’s winter policy closes Belfer and Taubman. Follow the mapped route to Wexner."
        if identity == "visitor":
            message += " Show a photo ID to Security and confirm visitor hours there."
            if alternative["event_guest_registration_required"]:
                message += " The host must register event guests in advance."
        result = {**base, "status": "ROUTE", "distance_m": meters, "route": points,
                "reason": message, "network_source": "Harvard campus walking pathways",
                "arrival_scope": "hks_exterior_door", "step_free_unverified": True,
                "door": {"node": WEXNER_DOOR, "label": "Wexner south courtyard door",
                         "point": self.hks_approach.doors[WEXNER_DOOR], "source": HKS_MAP_URL},
                "hks_access": access, "arrival_estimate_local": arrival.isoformat(),
                "permission_verified_at_site": False, "revalidate_at": end.isoformat()}
        if joined:
            result.update(network_source="Reviewed JFK sidewalks and Harvard campus walking pathways",
                          native_arc_ids=street_edges,
                          hks_street_join={"street_m": joined.street_m, "surface_connector_m": joined.link_m,
                                           "campus_m": joined.campus_m, "points": self.hks_join.endpoints,
                                           "source": "Cambridge public at-grade sidewalk surfaces"})
        return result

    @cached_property
    def plaza_fence(self):
        way = self.nav.graph.ways.get(PLAZA_FENCE_WAY, {})
        tags, nodes = way.get("tags", {}), way.get("nodes", ())
        if tags.get("barrier") == "fence" and tags.get("landuse") == "construction" and len(nodes) >= 4 and nodes[0] == nodes[-1]:
            shape = self.nav.graph.polygon(PLAZA_FENCE_WAY)
            if shape.is_valid and not shape.is_empty:
                return shape
        return None

    def plaza_construction(self, row, now, fresh_after):
        if self.plaza_fence is None:
            return None
        view = {"state": "MAP_REFERENCE", "source": KIOSK_PROJECT_URL, "map_way": PLAZA_FENCE_WAY,
                "outline": list(self.plaza_fence.exterior.coords)}
        if not row or row.get("url") != KIOSK_PROJECT_URL or row["status"] != "FETCHED":
            return view
        checked = row["checked_at"]
        if not fresh_after < checked.timestamp() <= now.timestamp():
            return view
        view["checked_at"] = checked.isoformat()
        if week := row.get("plaza_work_week"):
            starts = date.fromisoformat(week["week_of"])
            if starts <= now.astimezone(NY).date() < starts + timedelta(days=7):
                view.update(state="WORK_LISTED", **week)
        return view

    def entrance_options(self, state, status):
        scheduled = {}
        for event in status["upcoming"]:
            if (event["mode"] == "motor_vehicle"
                    or event["action"] not in {"CLOSE", "LIMIT_ENTRY", "EVACUATE"}
                    or event["scope"] != "door" or event["key"] not in DOOR_TARGETS):
                continue
            node = DOOR_TARGETS[event["key"]]
            if node not in scheduled or datetime.fromisoformat(event["start"]) < datetime.fromisoformat(scheduled[node]["start"]):
                scheduled[node] = event
        options = {}
        for building, locations in self.entrance_map.items():
            hours = status["schedule"][building]
            if building in state.closed_buildings or hours == "SCHEDULED_CLOSED":
                building_access = "LIBRARY_CLOSED"
            elif (hours != "SCHEDULED_OPEN" or status.get("notice_state_unavailable")
                    or status.get("notice_refresh_pending") or state.unresolved_entrance(building)
                    or building == "lamont" and any(event.key == LAMONT_SHARED_APPROACH for event in state.events)):
                building_access = "ACCESS_UNCONFIRMED"
            else:
                building_access = "CHECK_ROUTE"
            options[building] = [
                {**entrance, "status": "ENTRANCE_RESTRICTED" if entrance["node"] in state.closed_doors else building_access,
                 "upcoming": scheduled.get(entrance["node"])}
                for entrance in locations
            ]
        return options

    @staticmethod
    def reviewed_window_end_seen(entry, row, now):
        return (row is not None and row["hash"] == entry.source_sha256
                and entry.mask.end <= row["checked_at"] <= now)

    @staticmethod
    def gate_notices(status, target):
        return [event for event in (*status["events"],*status.get("pending_gates",()))
                if event["target"] == target and event["scope"] in {"gate","sidewalk"}]

    def gate_window_check(self, legs, status, now):
        if not legs:
            return None, None
        reviewed = status["yard_access"]
        next_check = None
        with self.lock:
            policy = self.yard_policy
        for leg in legs:
            crossing_start = now + timedelta(seconds=leg["begin_m"]/WALKING_METRES_PER_SECOND)
            crossing_duration = timedelta(seconds=leg["end_m"]/WALKING_METRES_PER_SECOND)
            crossing_end = now + crossing_duration
            listed = GATE_LIST_NAMES[leg["gate"]]
            for moment in (crossing_start,crossing_end):
                view = policy.view(moment) if policy else None
                if (not view or not reviewed or not reviewed["public_access_posted"] or not view["public_access_posted"]
                        or listed not in view["entry_gates"]
                        or view["review_sha256"] != reviewed["review_sha256"]):
                    return {"reason":f"The reviewed permission window may end before reaching {leg['gate']}."}, None
            public_end = at(policy.public_through + timedelta(days=1), datetime.min.time())
            cutoff = min(policy.end, public_end) - crossing_duration
            next_check = cutoff if next_check is None else min(next_check, cutoff)
            target = GATE_TARGETS[leg["gate"]]
            for item in status["upcoming"]:
                affected = item["scope"] == "yard_entry" or (
                    item["target"] == target and item["scope"] in {"gate","sidewalk"})
                if not affected or item["mode"] == "motor_vehicle" or item["action"] not in {"CLOSE","LIMIT_ENTRY"}:
                    continue
                begins = datetime.fromisoformat(item["start"])
                ends = datetime.fromisoformat(item["end"]) if item["end"] else None
                if begins <= crossing_end and (ends is None or crossing_start < ends):
                    return {"reason":f"A published restriction overlaps the estimated crossing at {leg['gate']}.",
                            "events":[item]}, None
                if crossing_end < begins:
                    next_check = min(next_check, begins - crossing_duration)
        return None, next_check

    def gate_window_conflict(self, legs, status, now):
        return self.gate_window_check(legs, status, now)[0]

    def upcoming_route_check(self, route, departures, now, *, native_arcs=None):
        windows = []
        for event in departures:
            theatre = event["target"] == "theatre" and event["mode"] == "foot" and event["action"] == "CLOSE"
            brattle = self.nav.brattle_arcs and brattle_scope(
                event.get("source", ""), event["target"], event.get("scope"), event["mode"], event["action"]
            )
            reviewed = event.get("scope") == "reviewed_footway"
            edges = frozenset(event["native_arc_ids"]) if reviewed else self.nav.brattle_arcs
            if reviewed and native_arcs is not None:
                edges = edges.intersection(native_arcs)
                if not edges:
                    continue
            if theatre or brattle or reviewed:
                bounds = self.theatre_bounds if theatre else self.brattle_bounds
                if reviewed:
                    points = [self.nav.graph.segments[edge].bounds for edge in edges]
                    bounds = (min(b[0] for b in points), min(b[1] for b in points),
                              max(b[2] for b in points), max(b[3] for b in points))
                windows.append((event, datetime.fromisoformat(event["start"]),
                                datetime.fromisoformat(event["end"]) if event["end"] else None,
                                theatre, bounds, edges))
        if not windows:
            return None, None
        elapsed = 0.0
        next_check = None
        for a,b in zip(route,route[1:]):
            finish = elapsed+math.dist(a,b)/WALKING_METRES_PER_SECOND
            left, right = sorted((a[0], b[0]))
            bottom, top = sorted((a[1], b[1]))
            segment = None
            for event, start, end, theatre, bounds, edges in windows:
                min_x, min_y, max_x, max_y = bounds
                if right < min_x or left > max_x or top < min_y or bottom > max_y:
                    continue
                if end is not None and now+timedelta(seconds=elapsed) >= end:
                    continue
                if segment is None:
                    segment = LineString([a,b])
                affected = (segment.relate_pattern(self.nav.theatre,"T********") if theatre else
                            any(segment.intersection(self.nav.graph.segments[edge]).length > .001
                                for edge in self.nav.graph.index.query(segment) if edge in edges))
                if not affected:
                    continue
                deadline = start - timedelta(seconds=finish)
                if deadline <= now:
                    return event, None
                if next_check is None or deadline < next_check:
                    next_check = deadline
            elapsed = finish
        return None, next_check

    def upcoming_conflict(self, route, departures, now):
        return self.upcoming_route_check(route, departures, now)[0]

    def native_step_free(self, data):
        return not self.nav.brattle_arcs or data.get("step_free") is True

    def native_stairs(self, route):
        return sum(self.nav.graph.arcs[edge].stairs for edge in route.native_arc_ids)

    def describe_jfk(self, result, data, origin=None):
        graph = self.nav.graph
        edges = getattr(graph, "jfk_arcs", ())
        if not edges:
            return result
        if result["status"] == "ROUTE":
            used = result.get("native_arc_ids", result.get("arc_ids", ()))
            if edges.intersection(used):
                result["jfk_approach"] = {"source": graph.jfk_source["url"], "field_access_verified": False,
                                          "step_free_verified": False}
                if getattr(graph, "east_river_arcs", frozenset()).intersection(used):
                    result["jfk_approach"]["east_river"] = True
        elif data.get("step_free") is True and result["status"] in {"UNKNOWN_START", "NO_LEGAL_ROUTE", "UNKNOWN_CONNECTION"}:
            start = graph.bind(float(data["x"]), float(data["y"])) if origin is None else origin.street()
            if start is not None:
                local = graph.outgoing[start.node] if start.node is not None else {arc for _, _, arc in start.seeds}
                if getattr(graph, "east_river_arcs", frozenset()).intersection(local):
                    result["reason"] = "Step-free access on the eastern river approach remains unverified."
                elif edges.intersection(local):
                    result["reason"] = "A mapped JFK approach is present. Step-free access on this approach remains unverified."
        return result

    def plan(self, data, *, now=None):
        building = data["building"]
        visit = data.get("visit_service")
        if visit is not None and (building != "lamont" or visit != WOODBERRY):
            raise ValueError("Unknown destination service")
        avoid = data.get("avoid_walkway")
        if avoid is not None and avoid not in (WALKWAY, ELIOT_HOUSE_WALKWAY):
            raise ValueError("Unknown sidewalk preference")
        now = now or datetime.now(NY)
        sources = self.read_sources()
        state, status = self.evaluate_sources(sources, now)
        if building == WEXNER:
            return self.plan_hks(data, sources, state, status, now, avoid)
        if status.get("notice_state_unavailable"):
            return {"status": "NOTICE_STATE_UNAVAILABLE",
                    "reason": "Saved restrictions could not be checked. Refresh access information before starting.",
                    "source_status": status}
        if status.get("calendar_closure_preview") and status["schedule"].get(building) == "SCHEDULED_CLOSED":
            if avoid is None or avoid in self.walkway_choices:
                return self.calendar_closed_details({"status": "BUILDING_CLOSED", "building": building,
                                                     "source_status": status}, status, building)
            return {"status": "NOTICE_REFRESH_PENDING", "reason": "Waiting for the first current access check.",
                    "source_status": status}
        if status.get("notice_refresh_pending") and not self.gate_notices(status, building):
            if avoid is None and building == YARD_ENTRY and (early := self.plan_pending_kiosk(data, status, now)) is not None:
                return early
            return {"status": "NOTICE_REFRESH_PENDING",
                    "reason": "Waiting for the first current access check.",
                    "source_status": status}
        is_gate = building == YARD_ENTRY or building in GATE_TARGETS.values()
        if building in HALLS:
            return plan_hall(self, data, state, status, now, WALKING_METRES_PER_SECOND)
        if not is_gate and status["schedule"].get(building) == "UNKNOWN":
            return {"status": "SCHEDULE_UNAVAILABLE", "reason": "The current official library schedule is unavailable.",
                    "source_status": status}
        if visit == WOODBERRY and (refusal := self.woodberry_refusal(data, status)):
            return refusal
        if data.get("allow_exterior") is True and building in BUILDINGS and visit is None:
            # A request-local policy. The published schedule, revision and original restrictions stay intact.
            state = state.for_exterior(building)
            status = {**status, "exterior_destination": building}
        if avoid is not None:
            choice = self.walkway_choices.get(avoid)
            if not choice:
                return {"status": "AVOIDANCE_UNAVAILABLE", "reason": "This map cannot check the selected sidewalk preference.",
                        "source_status": status}
            state = replace(state, closed_arcs=state.closed_arcs.union(choice["native_arc_ids"]))
        result = self.plan_with_state(data, state, status, now, is_gate, sources=sources)
        if result["status"] == "ROUTE" and status.get("crosswalk_schedule_reviews"):
            route_arcs = result.get("native_arc_ids", () if result.get("network_source") else result.get("arc_ids", ()))
            if self.nav.brattle_arcs.intersection(route_arcs):
                return {"status": "UNVERIFIED_CROSSWALK_ACCESS", "building": building, "source_status": status,
                        "reason": "The route uses a Brattle Street crossing with an unresolved schedule change. Follow posted directions.",
                        "events": status["crosswalk_schedule_reviews"]}
        for approach in ("quincy", "church"):
            graph = self.nav.graph
            approach_arcs = getattr(graph, f"{approach}_arcs", ())
            if not approach_arcs:
                continue
            if result["status"] == "ROUTE" and approach_arcs.intersection(result.get("native_arc_ids", ())):
                result[f"{approach}_approach"] = True
                result["step_free_unverified"] = True
            elif data.get("step_free") is True and result["status"] in {"UNKNOWN_START", "NO_LEGAL_ROUTE", "UNKNOWN_CONNECTION"}:
                start = graph.bind(float(data["x"]), float(data["y"]))
                if start is not None:
                    local = graph.outgoing[start.node] if start.node is not None else (arc for _, _, arc in start.seeds)
                    if approach_arcs.intersection(local):
                        result["reason"] = f"Step-free access on the mapped {approach.title()} approach remains unverified."
        if avoid is not None:
            result["walkway_avoidance"] = choice
        if self.plaza_fence is not None:
            if result["status"] == "UNKNOWN_START" and self.plaza_fence.contains(Point(float(data["x"]), float(data["y"]))):
                result["reason"] = ("The pin is inside the mapped Harvard Square Plaza work area. "
                                    "Choose a public sidewalk near your actual position.")
                result["plaza_context"] = "UNROUTABLE_MAPPED_WORKSITE_START"
            elif result["status"] == "ROUTE":
                points = result["route"]
                geometry = Point(points[0]) if len(points) == 1 else LineString(points)
                distance = self.plaza_fence.distance(geometry)
                if distance <= PLAZA_NOTICE_DISTANCE_M:
                    result["plaza_context"] = "ROUTE_NEAR_MAPPED_WORKSITE"
                    result["mapped_plaza_distance_m"] = distance
        return explain_origin(result, data, self.nav.graph)

    @staticmethod
    def woodberry_refusal(data, status):
        room = status.get(WOODBERRY) or {}
        base = {"building": "lamont", "source_status": status, "calendar_url": HOURS_URL}
        if room.get("schedule") == "SCHEDULED_CLOSED":
            return {**base, "status": "SERVICE_CLOSED", "reason": "The official calendar lists the Woodberry Poetry Room as closed."}
        if room.get("schedule") != "SCHEDULED_OPEN" or not room.get("policy_confirmed"):
            return {**base, "status": "SERVICE_ACCESS_UNCONFIRMED",
                    "reason": "Wait for current Woodberry hours and visitor instructions before starting this walk."}
        if data["identity"] not in {"visitor", "harvard_id"}:
            return {**base, "status": "SERVICE_ACCESS_UNCONFIRMED", "reason": "Choose your access profile to check Woodberry entry."}
        return None

    def plan_with_state(self, data, state, status, now, is_gate, *, sources=None):
        building = data["building"]
        if (self.johnston_gate and (is_gate or building in BUILDINGS) and data["identity"] in YARD_ACCESS_PROFILES
                and self.johnston_gate.recess.covers(Point(float(data["x"]), float(data["y"])))):
            return {"building": building, "status": "UNKNOWN_START", "source_status": status,
                    "reason": "Choose a mapped point beyond the gate approach, on the public sidewalk or inside the gate."}
        origin = (RequestBindings(data, self.nav.graph, self.surveyed)
                  if self.reuse_start_binding and self.surveyed is not None else None)
        if building == YARD_ENTRY:
            return self.describe_jfk(self.plan_yard_entry(data, state, status, now, origin=origin), data, origin)
        if is_gate:
            return self.describe_jfk(self.plan_yard_gate(data, state, status, now, origin=origin), data, origin)
        search_state = state
        avoided = []
        avoided_scopes = set()
        first_refusal = None
        while True:
            result = self.route_candidate(data, search_state, status, now, origin=origin)
            if result["status"] == "ROUTE":
                result = self.check_celebration_entry_scope(data, state, result)
            result, forecast = self.check_candidate(result, state, status, now, building, sources=sources,
                                                    visit_service=data.get("visit_service"))
            through_johnston = self.johnston_widener_candidate(data, search_state, status, now, origin=origin)
            if through_johnston is not None and (
                result["status"] != "ROUTE"
                or data.get("preferred_door") == WIDENER_MAIN and result["door"]["node"] != WIDENER_MAIN
                or through_johnston["distance_m"] < result["distance_m"]
            ):
                checked, _ = self.check_candidate(through_johnston, state, status, now, building, sources=sources)
                if checked["status"] == "ROUTE":
                    result, forecast = checked, None
                elif result["status"] == "ROUTE":
                    for event in checked.get("events", ()):
                        if event["target"] == JOHNSTON_TARGET and event["scope"] in {"gate", "sidewalk"}:
                            field = "planned_avoidance" if event in status["upcoming"] else "gate_avoidance"
                            result[field] = [*result.get(field, ()), event]
            if result["status"] == "ROUTE":
                if avoided:
                    result["planned_avoidance"] = [*avoided, *result.get("planned_avoidance", ())]
                break
            if forecast is None or forecast["key"] in avoided_scopes:
                # Retain the actionable reason when a fallback is unavailable.
                result = first_refusal or result
                if (first_refusal is None and building == "widener" and data["identity"] == "harvard_id"
                        and result["status"] in {"NO_LEGAL_ROUTE", "UNKNOWN_START"}):
                    if cut := self.east_river_cut(data, state, status, origin):
                        other_access = [event for event in result.get("events", ()) if event["target"] == building]
                        cut["events"] = [*other_access, *cut["events"]]
                        result = {**result, **cut}
                break
            first_refusal = first_refusal or result
            avoided.append(forecast)
            avoided_scopes.add(forecast["key"])
            if forecast["scope"] == "crosswalk":
                search_state = replace(search_state, closed_arcs=search_state.closed_arcs | self.nav.brattle_arcs)
            elif forecast["scope"] == "reviewed_footway":
                search_state = replace(search_state, closed_arcs=search_state.closed_arcs | set(forecast["native_arc_ids"]))
            else:
                door = DOOR_TARGETS[forecast["key"]]
                search_state = replace(search_state, closed_doors=search_state.closed_doors | {door},
                                       closed_arcs=search_state.closed_arcs | self.nav.door_closure_arcs(door))
        result["source_status"] = status
        return self.describe_jfk(result, data, origin)

    def check_celebration_entry_scope(self, data, state, result):
        limits = [event for event in state.events if event.scope == "yard_entry"]
        if not any(entry_only(event) for event in limits):
            return result
        yard = self.surveyed.yard_area if self.surveyed else None
        points = result.get("route")
        if (yard is not None and points and data["identity"] == "harvard_id"
                and all(entry_only(event) for event in limits) and not result.get("gate_legs")
                and not result.get("gate_arc_ids")):
            origin = float(data["x"]), float(data["y"])
            walk = LineString([origin, *points]) if len(points) > 1 or tuple(points[0]) != origin else Point(origin)
            if yard.covers(walk) and not yard.boundary.intersects(walk):
                return {**result, "events": [encode_claim(event) for event in state.events],
                        "yard_entry_scope": "ROUTE_STAYS_INSIDE_YARD"}
        return {"building": data["building"], "status": "GATE_ACCESS_UNCERTAIN",
                "reason": "The published event limits Yard entry to listed gates and Harvard ID holders.",
                "events": [encode_claim(event) for event in limits]}

    @cached_property
    def kiosk_footprint(self):
        return unary_union([self.nav.graph.segments[arc] for arc in self.nav.brattle_arcs])

    def plan_pending_kiosk(self, data, waiting, now):
        preview = self.snapshot(now, preview_kiosk=True)
        if preview is None:
            return None
        state, status = preview
        yard = status.get("yard_access") or {}
        if (status["notice_refresh_pending"] or not yard.get("public_access_posted")
                or yard.get("public_source_check", {}).get("status") != "PUBLISHED_DATES_MATCH"
                or self.nav.brattle_arcs & state.closed_arcs):
            return None

        def outside_footprint(route):
            if route["status"] != "ROUTE":
                return True
            return (len(route["route"]) > 1
                    and not self.nav.brattle_arcs.intersection(route.get("native_arc_ids", ()))
                    and not LineString(route["route"]).intersects(self.kiosk_footprint))

        origin = RequestBindings(data, self.nav.graph, self.surveyed) if self.reuse_start_binding else None
        open_result = self.plan_yard_entry(data, state, status, now, origin=origin, route_check=outside_footprint)
        if open_result["status"] != "ROUTE":
            return None
        worst = replace(state, closed_arcs=state.closed_arcs | self.nav.brattle_arcs)
        closed_result = self.plan_yard_entry(data, worst, status, now, origin=origin)

        def trip_fields(result):
            keys = ("status", "gate_selection", "door", "route", "native_arc_ids", "arc_ids", "distance_m",
                    "revalidate_at", "gate_legs", "gate_arc_ids", "street_junction")
            return tuple(result.get(key) for key in keys)

        if trip_fields(open_result) != trip_fields(closed_result):
            return None
        current = self.snapshot(now, preview_kiosk=True)
        if current is None or current[1]["revision"] != status["revision"]:
            return None
        open_result["source_status"] = {**status, "revision": waiting["revision"],
                                       "notice_refresh_pending": True, "route_checked_while_pending": KIOSK_SOURCE_ID}
        return self.describe_jfk(open_result, data, origin)

    def route_candidate(self, data, state, status, now, *, origin=None):
        building = data["building"]
        if building == "lamont" and building not in state.closed_buildings:
            shared = [encode_claim(event) for event in state.events if event.key == LAMONT_SHARED_APPROACH]
            if shared:
                return {"building": building, "status": "ENTRANCE_UNAVAILABLE", "events": shared,
                        "reason": "A notice affects the shared Quincy Street approach to Lamont."}
        preferred = data.get("preferred_door")
        if type(preferred) is not int:
            preferred = None
        point = float(data["x"]), float(data["y"])
        native_state = state
        if self.surveyed and self.surveyed.yard_area is not None:
            native_state = replace(state, closed_arcs=state.closed_arcs | self.surveyed.native_restrictions(point))
            limits = [event for event in state.events if event.scope == "yard_entry"]
            if (data["identity"] == "harvard_id" and self.surveyed.yard_area.contains(Point(point))
                    and limits and all(entry_only(event) for event in limits)):
                native_state = replace(native_state, events=tuple(event for event in state.events
                                                               if event.scope != "yard_entry"))
        result = self.nav.plan(*point, building, data["identity"], native_state,
                               preferred=preferred, step_free=data.get("step_free") is True, optimize=True,
                               bind_start=origin.street if origin is not None else None)
        if (self.surveyed and result["status"] == "ROUTE"
                and self.surveyed.crosses_yard_boundary(point, result["start"])):
            result = {"building": building, "status": "UNKNOWN_START",
                      "reason": "Choose a point on a mapped path on your side of the Yard boundary."}
        approach = OFFICIAL_ENTRANCE_LOCATIONS[building]
        permitted_approach = building == "houghton" or (
            building in {"lamont","widener"} and data["identity"] == "harvard_id") or data.get("visit_service") == WOODBERRY
        if building == "widener" and result["status"] == "ROUTE" and preferred != approach["map_object"]:
            # Keep the proven main-door route while it satisfies the user constraints.
            permitted_approach = False
        if (self.surveyed and permitted_approach and (status["schedule"][building] == "SCHEDULED_OPEN"
                or status.get("exterior_destination") == building and building in state.calendar_only)
                and building not in state.closed_buildings and not state.unresolved_entrance(building)):
            if building == "lamont" and LAMONT_AUTOMATIC in state.closed_doors:
                if data.get("visit_service") == WOODBERRY:
                    return {"building": building, "status": "ENTRANCE_UNAVAILABLE",
                            "reason": "A notice affects the Quincy Street automatic entrance used for Woodberry visits."}
                if (LAMONT_STANDARD in state.closed_doors or LAMONT_STANDARD not in self.surveyed.safe_approaches
                        or data.get("step_free") is True or not state.lamont_standard_directives):
                    return {**result, "status": "ENTRANCE_UNAVAILABLE",
                            "reason": "A notice affects the Lamont automatic door. No alternate meets your access settings."}
                approach = LAMONT_STANDARD_ENTRANCE
            poi = approach["map_object"]
            gate = status["yard_access"]
            allowed_gates = gate["entry_gates"] if (
                gate and gate["public_access_posted"]
                and not any(event.scope=="yard_entry" for event in state.events)
            ) else ()
            allowed_gates = set(allowed_gates)
            gate_restrictions = {gate_name: self.gate_notices(status, target)
                                 for gate_name, target in SURVEYED_GATES.items()}
            for gate_name, notices in gate_restrictions.items():
                if notices:
                    allowed_gates.discard(GATE_LIST_NAMES[gate_name])
            primary_gate = "Morgan Gate" if building == "widener" else "Solomon Gate"
            if building == "widener" and self.widener_north_join and result["status"] != "ROUTE":
                if result["status"] == "ENTRANCE_UNAVAILABLE" and {WIDENER_MAIN, poi} <= state.closed_doors:
                    return {**result, "status": "ENTRANCE_UNAVAILABLE",
                            "reason": "Access notices restrict both mapped Widener entrances."}
                if (WIDENER_MAIN not in state.closed_doors and (poi in state.closed_doors or preferred == WIDENER_MAIN)
                        and data.get("step_free") is not True):
                    north = self.widener_north_candidate(data, point, allowed_gates, state, status, now, origin=origin)
                    if north is not None:
                        return north
            outdoor_target = self.surveyed.safe_approaches[LAMONT_STANDARD][0] if poi == LAMONT_STANDARD else None
            surveyed, avoided_gates = (None, ()) if poi in state.closed_doors else self.choose_surveyed_walk(
                data, point, poi, primary_gate, allowed_gates, state, status, now, origin=origin,
                target_override=outdoor_target)
            if surveyed:
                path = surveyed.campus_path
                completed_door = poi != LAMONT_STANDARD and path.door == self.surveyed.door_nodes[poi]
                terminal_gap = 0.0 if completed_door else self.surveyed.safe_approaches[poi][1]
                gate_names = [name for name, edges in (("Solomon Gate",self.surveyed.unaudited_gate),
                                                      ("Morgan Gate",self.surveyed.morgan_gate))
                              if edges.intersection(path.edges)]
                result = {
                    "building": building, "status": "ROUTE", **surveyed.api_fields(),
                    "stairs_on_route": self.native_stairs(surveyed), "door": {**approach,"node":approach["map_object"]},
                    "gate_arc_ids": sorted(set(path.edges)&self.surveyed.gate_arcs),
                    "gate_names": gate_names,
                    "gate_legs":self.surveyed.entry_legs(surveyed),
                    "arrival_scope": "exterior" if completed_door else "entrance_approach",
                    "door_gap_m": terminal_gap,
                    "permission_verified_at_site": False, "events": [encode_claim(e) for e in state.events],
                    "uncertain": list(state.uncertain),
                }
                if poi == LAMONT_STANDARD:
                    result["step_free_unverified"] = True
                if self.surveyed.yard_connector_arcs.intersection(path.edges):
                    result["yard_connector"] = {"source": WALKING_SOURCE, "stairs_required": True,
                                                "field_access_verified": False}
                    prefix = "OpenStreetMap sidewalks and " if surveyed.junction else ""
                    result["network_source"] = prefix + "Harvard campus walking paths"
                if gate_names and primary_gate not in gate_names and gate_restrictions[primary_gate]:
                    result["gate_avoidance"] = gate_restrictions[primary_gate]
                if avoided_gates:
                    result["planned_avoidance"] = avoided_gates
            elif (self.surveyed.yard_connector_arcs and all(gate_restrictions.values())
                  and result["status"] != "ROUTE" and poi not in state.closed_doors):
                reason = "Access notices affect both reviewed Yard gates. No eligible route to this entrance was found."
                result.update(status="GATE_ACCESS_UNCERTAIN", reason=reason,
                              events=[item for notices in gate_restrictions.values() for item in notices])
            elif (data.get("step_free") is True and self.surveyed.yard_connector_arcs and allowed_gates
                  and GATE_LIST_NAMES[primary_gate] not in allowed_gates and result["status"] != "ROUTE"):
                result["reason"] = "No verified step-free route through the available Yard gates. The mapped inner link requires stairs."
        if status["schedule"][building] == "SCHEDULED_CLOSED" and status.get("exterior_destination") != building:
            return self.calendar_closed_details(result, status, building)
        return result

    @staticmethod
    def calendar_closed_details(result, status, building):
        result["reason"] = "The official Harvard Library calendar lists this building as closed."
        result["calendar_url"] = HOURS_URL
        if next_open := status["calendar_next_open_at"].get(building):
            result["next_opening_local"] = next_open
        if building in OFFICIAL_ENTRANCE_LOCATIONS:
            result["entrance_reference"] = OFFICIAL_ENTRANCE_LOCATIONS[building]
        return result

    def widener_north_candidate(self, data, point, gates, state, status, now, *, origin, exterior_door=None):
        junction = self.widener_north_join
        graph = self.nav.graph
        blocked = state.closed_arcs | self.surveyed.native_inside_only
        if state.active_candidate_area:
            blocked |= self.nav.theatre_arcs
        goal = exterior_door["node"] if exterior_door else WIDENER_MAIN
        tail = graph.search(junction.native_start, {goal}, blocked, step_free=False, astar=True)
        if tail is None:
            return None
        walk, avoided = self.choose_surveyed_walk(data, point, None, "Morgan Gate", gates, state, status, now,
                                                  origin=origin, target_override=junction.campus_node)
        if walk is None:
            return None
        fields = walk.api_fields()
        legs = self.surveyed.entry_legs(walk)
        fields.update(
            route=walk.route + graph.geometry(junction.native_start, tail),
            distance_m=walk.meters + junction.native_start.gap_m + tail.meters,
            native_arc_ids=walk.native_arc_ids + tail.edges,
            network_source="Harvard campus walking paths and OpenStreetMap sidewalks",
            yard_map_join=junction.public_record(),
        )
        return {
            **fields, "building": data["building"] if exterior_door else "widener", "status": "ROUTE",
            "door": exterior_door or asdict(self.nav.entrances[WIDENER_MAIN]), "arrival_scope": "exterior",
            "gate_arc_ids": sorted(set(walk.campus_path.edges) & self.surveyed.gate_arcs),
            "gate_names": [leg["gate"] for leg in legs], "gate_legs": legs,
            "stairs_on_route": self.native_stairs(walk) + sum(graph.arcs[i].stairs for i in tail.edges),
            "permission_verified_at_site": False, "events": [encode_claim(e) for e in state.events],
            "uncertain": list(state.uncertain),
            **({"planned_avoidance": avoided} if avoided else {}),
        }

    def johnston_widener_candidate(self, data, state, status, now, *, origin):
        """Continue from the exact reviewed Johnston landing to the mapped north door."""
        if (data["building"] != "widener" or data["identity"] != "harvard_id"
                or data.get("step_free") is True or data.get("preferred_door") not in (None, WIDENER_MAIN)
                or not self.johnston_gate or (status["schedule"]["widener"] != "SCHEDULED_OPEN"
                    and not (status.get("exterior_destination") == "widener" and "widener" in state.calendar_only))
                or "widener" in state.closed_buildings or state.unresolved_entrance("widener")
                or WIDENER_MAIN in state.closed_doors):
            return None
        point = Point(float(data["x"]), float(data["y"]))
        if self.surveyed.yard_area.covers(point):
            return None
        prefix = self.plan_yard_gate({**data, "building": JOHNSTON_TARGET}, state, status, now,
                                    origin=origin, check_window=False)
        if prefix["status"] != "ROUTE":
            return None

        node = JOHNSTON_NODES[-1]
        inside = Start(self.nav.graph.positions[node], node, (), 0)
        closed = state.closed_arcs | self.surveyed.native_inside_only
        if state.active_candidate_area:
            closed |= self.nav.theatre_arcs
        tail = self.nav.plan(*inside.point, "widener", data["identity"], replace(state, closed_arcs=closed),
                             preferred=WIDENER_MAIN, astar=True, bind_start=lambda: inside)
        if tail["status"] != "ROUTE" or tail["door"]["node"] != WIDENER_MAIN or tail["route"][0] != prefix["route"][-1]:
            return None
        return {**tail, "start": prefix["start"], "click_gap_m": prefix["click_gap_m"],
                "route": [*prefix["route"], *tail["route"][1:]],
                "distance_m": prefix["distance_m"] + tail["distance_m"],
                "native_arc_ids": (*prefix["native_arc_ids"], *tail["arc_ids"]), "arc_ids": (),
                "gate_arc_ids": prefix["gate_arc_ids"], "gate_legs": prefix["gate_legs"],
                "gate_names": prefix["gate_names"], "reviewed_osm_gate": prefix["reviewed_osm_gate"],
                "stairs_on_route": prefix["stairs_on_route"] + tail["stairs_on_route"],
                "network_source": prefix["network_source"], "step_free_unverified": True,
                "deferred_gate_notices": prefix.get("deferred_gate_notices", ()),
                "reason": "Via Johnston Gate to the mapped Widener north entrance."}

    def choose_surveyed_walk(self, data, point, poi, primary_gate, allowed_gates, state, status, now, *,
                             origin=None, target_override=None):
        enhanced = bool(self.surveyed.yard_connector_arcs)
        allow_stairs = enhanced and data.get("step_free") is not True
        other_gate = next(gate for gate in SURVEYED_GATES if gate != primary_gate)
        candidates = []
        target = self.surveyed.door_target(poi, True) if target_override is None else target_override
        theatre = self.nav.theatre if state.active_candidate_area else None
        native_closed = state.closed_arcs
        if enhanced:
            # The exact sidewalk extent is unknown. Avoid the mapped street-side
            # sidewalk ways at that gate when looking for an alternate feeder.
            native_closed |= {edge for gate_name, junction in self.surveyed.street_junctions.items()
                              if any(item["scope"] == "sidewalk" for item in self.gate_notices(status, GATE_TARGETS[gate_name]))
                              for way in junction.review.native_sidewalk_ways for edge in self.nav.graph.by_way[way]}
        for feeder in (primary_gate, other_gate) if allow_stairs else (primary_gate,):
            walk = self.surveyed.walk_from_map(
                *point, target, native_closed, theatre, feeder=feeder,
                allow_solomon="Solomon" in allowed_gates and (not enhanced or feeder == "Solomon Gate"),
                allow_morgan="Widener" in allowed_gates and (not enhanced or feeder == "Morgan Gate"),
                native_step_free=self.native_step_free(data), campus_step_free=not allow_stairs,
                native_astar=enhanced, origin=origin)
            if walk is None:
                continue
            if not enhanced:
                return walk, ()
            legs = self.surveyed.entry_legs(walk)
            if walk.junction is None and not legs:
                return walk, ()
            if {leg["gate"] for leg in legs} == {feeder}:
                candidates.append((walk, legs))
        if not candidates:
            return None, ()
        candidates.sort(key=lambda candidate: candidate[0].meters)
        avoided_gates = []
        for walk, legs in candidates:
            conflict, _ = self.gate_window_check(legs, status, now)
            if not conflict:
                return walk, avoided_gates
            avoided_gates.extend(conflict.get("events", ()))
        # The caller will explain the earliest candidate's permission failure.
        return candidates[0][0], ()

    def check_candidate(self, result, state, status, now, building, *, sources=None, visit_service=None):
        if result["status"] != "ROUTE":
            return result, None
        if notices := result.pop("deferred_gate_notices", ()):
            return {"status": "RESTRICTION_DURING_WALK", "building": building, "events": notices,
                    "reason": "A notice affects Johnston Gate or its walking approach."}, None
        duration = timedelta(seconds=result["distance_m"] / WALKING_METRES_PER_SECOND)
        arrival = now + duration
        native_arcs = result.get("native_arc_ids", result.get("arc_ids"))
        impending, path_check = self.upcoming_route_check(result["route"], status["upcoming"], now,
                                                         native_arcs=native_arcs)
        gate_conflict, gate_check = self.gate_window_check(result.get("gate_legs", ()), status, now)
        refusal = {"status": "RESTRICTION_DURING_WALK", "building": building}
        if gate_conflict:
            return {**refusal, **gate_conflict}, None
        if impending:
            forecast = impending if (impending["scope"] == "reviewed_footway" or
                                     brattle_scope(impending["source"], impending["target"], impending["scope"],
                                                   impending["mode"], impending["action"])) else None
            return {**refusal, "reason": "A planned closure may affect this walk.", "events": [impending]}, forecast

        if sources is None:
            arrival_state, then = self.snapshot(arrival)
        else:
            arrival_state, then = self.evaluate_sources(
                sources, arrival, include_route_revisions=False, arrival_access_only=True
            )
        hours = arrival_state.library_hours or state.library_hours
        arrival_schedule, library_end = hours.at(building, arrival) if hours else (then["schedule"][building], None)
        exterior = status.get("exterior_destination") == building and visit_service is None
        if exterior:
            arrival_state = arrival_state.for_exterior(building)
            if status["schedule"][building] == "SCHEDULED_CLOSED" or arrival_schedule == "SCHEDULED_CLOSED":
                if result.get("arrival_scope") not in {"exterior", "entrance_approach"}:
                    return {**refusal, "reason": "No verified outdoor endpoint."}, None
                result.update(exterior_only=True, interior_access_granted=False,
                              closed_at_departure=status["schedule"][building] == "SCHEDULED_CLOSED",
                              closed_at_arrival=arrival_schedule == "SCHEDULED_CLOSED")
        if arrival_schedule == "SCHEDULED_CLOSED" and not exterior:
            refusal = {"status": "ARRIVAL_AFTER_CLOSE", "reason": "The calendar shows closure at the estimated arrival.",
                       "calendar_url": HOURS_URL, "building": building, "arrival_estimate_local": arrival.isoformat()}
            if closing_at := status["calendar_closing_at"].get(building):
                refusal["calendar_closed_at"] = closing_at
            return refusal, None

        door = result["door"]["node"]
        terminal_check = None
        forecast = None
        for event in status["upcoming"]:
            if building == "lamont" and event["key"] == LAMONT_SHARED_APPROACH and event["action"] == "CLOSE":
                begins = datetime.fromisoformat(event["start"])
                if begins <= arrival:
                    return ({**refusal, "reason": "A planned restriction affects the shared Lamont approach.",
                             "events": [event]}, None)
                deadline = begins - duration
                terminal_check = deadline if terminal_check is None else min(terminal_check, deadline)
            exact_door = event["scope"] == "door" and DOOR_TARGETS.get(event["key"]) == door
            if (event["target"] != building or not (exact_door or event["scope"] == "building")
                    or event["mode"] == "motor_vehicle" or event["action"] not in {"CLOSE", "LIMIT_ENTRY", "EVACUATE"}):
                continue
            ends = datetime.fromisoformat(event["end"]) if event["end"] else None
            begins = datetime.fromisoformat(event["start"])
            if arrival < begins:
                deadline = begins - duration
                terminal_check = deadline if terminal_check is None else min(terminal_check, deadline)
            elif exact_door and (ends is None or arrival < ends):
                forecast = event
        if (building == "lamont" and
                (shared := [encode_claim(event) for event in arrival_state.events if event.key == LAMONT_SHARED_APPROACH])):
            return ({**refusal, "reason": "A notice affects the shared Quincy Street approach at your arrival.",
                     "events": shared}, None)
        if (building in arrival_state.closed_buildings or door in arrival_state.closed_doors
                or arrival_state.unresolved_entrance(building)):
            reasons = [encode_claim(event) for event in arrival_state.events if event.target == building]
            blocked_building = building in arrival_state.closed_buildings or arrival_state.unresolved_entrance(building)
            return ({**refusal, "reason": "An access notice affects the selected building or entrance at arrival.",
                     "events": reasons}, None if blocked_building else forecast)
        if door == LAMONT_STANDARD:
            directions = tuple(claim for claim in arrival_state.lamont_standard_directives if claim.active(arrival))
            if arrival_schedule != "SCHEDULED_OPEN" or not directions:
                return ({**refusal, "reason": "Use of the Lamont standard entrance is unconfirmed at your arrival time.",
                         "events": [encode_claim(event) for event in state.events if event.target == building]}, None)
            expiry = max(claim.end for claim in directions) - duration
            terminal_check = expiry if terminal_check is None else min(terminal_check, expiry)

        if arrival_schedule == "UNKNOWN":
            result["arrival_hours_uncertain"] = True
        result["arrival_estimate_local"] = arrival.isoformat()
        library_check = library_end - duration if library_end else None
        departure_end = status["calendar_closing_at"].get(building)
        departure_check = datetime.fromisoformat(departure_end) if departure_end else None
        recheck = min((value for value in (path_check, gate_check, library_check, departure_check, terminal_check)
                       if value is not None), default=None)
        if visit_service == WOODBERRY:
            approach = self.surveyed.safe_approaches.get(LAMONT_AUTOMATIC) if self.surveyed else None
            if (door != LAMONT_AUTOMATIC or not approach or result.get("arrival_scope") != "entrance_approach"
                    or tuple(result["route"][-1]) != self.surveyed.graph.positions[approach[0]]):
                return {**refusal, "status": "ENTRANCE_UNAVAILABLE",
                        "reason": "The published Woodberry instructions use the Quincy Street automatic entrance."}, None
            room_at_arrival, room_close = hours.at(WOODBERRY, arrival) if hours else ("UNKNOWN", None)
            room_policy_expiry = datetime.fromisoformat(status[WOODBERRY]["valid_until"])
            if room_at_arrival == "SCHEDULED_CLOSED":
                return {**refusal, "status": "ARRIVAL_AFTER_CLOSE", "calendar_url": HOURS_URL,
                        "reason": "The Woodberry Poetry Room is scheduled to be closed at arrival.",
                        "arrival_estimate_local": arrival.isoformat(),
                        "calendar_closed_at": status[WOODBERRY]["calendar_closing_at"]}, None
            if (arrival_schedule != "SCHEDULED_OPEN" or room_at_arrival != "SCHEDULED_OPEN"
                    or arrival >= room_policy_expiry):
                return {**refusal, "status": "SERVICE_ACCESS_UNCONFIRMED",
                        "reason": "Woodberry access is unconfirmed for the estimated arrival."}, None
            room_recheck = min(room_close, room_policy_expiry) - duration
            recheck = min(recheck, room_recheck) if recheck else room_recheck
            result["visit_service"] = {"id": WOODBERRY, "label": WOODBERRY_LABEL, "source": WOODBERRY_URL,
                                       "check_in_required": True, "photo_id_required_for_visitors": True,
                                       "interior_access_granted": False}
        if recheck is not None:
            result["revalidate_at"] = recheck.isoformat()
        return result, None

    def plan_yard_entry(self, data, state, status, now, *, origin=None, route_check=None):
        base = {"building": YARD_ENTRY, "source_status": status, "events": status["events"]}
        if data["identity"] not in YARD_ACCESS_PROFILES:
            raise ValueError("Unknown access profile")
        preference = data.get("preferred_yard_gate")
        if preference not in (None, DEXTER_GATE_ID):
            raise ValueError("Unsupported Yard entry preference")
        boundary = self.surveyed.yard_area if self.surveyed else None
        if boundary is not None and boundary.contains(Point(float(data["x"]), float(data["y"]))):
            return {**base, "status": "ALREADY_INSIDE_YARD",
                    "reason": "The selected point is inside the mapped Yard. Choose a building destination for onward directions."}
        yard = status["yard_access"]
        if yard and yard.get("gate_source_check", {}).get("status") == "REVIEW_REQUIRED":
            return {**base, "status": "GATE_ACCESS_UNCERTAIN",
                    "reason": "The latest Harvard Yard gate notice needs review before planning public entry."}
        if yard and yard.get("public_source_check", {}).get("status") == "REVIEW_REQUIRED":
            return {**base, "status": "GATE_ACCESS_UNCERTAIN",
                    "reason": "The current Harvard Visit page does not confirm the reviewed public-entry dates."}
        if boundary is None or not yard or not yard["public_access_posted"]:
            return {**base, "status": "GATE_ACCESS_UNCERTAIN",
                    "reason": "A reviewed public entry schedule and a checked Yard boundary are required."}
        restriction = next((row for row in yard.get("entry_restrictions", ()) if row["id"] == preference), None)
        available = dict(SURVEYED_GATES)
        if data.get("step_free") is not True:
            if self.wadsworth_gate:
                available[WADSWORTH_NAME] = WADSWORTH_TARGET
            if self.johnston_gate:
                available[JOHNSTON_NAME] = JOHNSTON_TARGET
        options = {name: self.plan_yard_gate({**data, "building": target}, state, status, now, origin=origin)
                   for name, target in available.items()}
        if route_check is not None and not all(route_check(route) for route in options.values()):
            return {**base, "status": "NOTICE_REFRESH_PENDING"}
        candidates = {name: route for name, route in options.items()
                      if route["status"] == "ROUTE"
                      and (route["gate_arc_ids"] or route.get("reviewed_osm_gate"))}
        selection = {"gate": None, "policy_restriction": restriction,
                     "alternatives": [{"gate": name, "status": "GATE_ACCESS_UNCERTAIN"
                                       if name not in candidates and route["status"] == "ROUTE" else route["status"],
                                       "distance_m": candidates[name]["distance_m"] if name in candidates else None}
                                      for name, route in options.items()]}
        if not candidates:
            river_failure = next((route for route in options.values() if route.get("east_river_restriction")), None)
            if river_failure is not None:
                return {**base, "status": river_failure["status"], "reason": river_failure["reason"],
                        "events": river_failure["events"], "gate_selection": selection,
                        "east_river_restriction": True}
            notices = [event for route in options.values() for event in route.get("events", ())]
            if all(route["status"] == "UNKNOWN_START" for route in options.values()):
                return {**base, "status": "UNKNOWN_START", "gate_selection": selection,
                        "reason": "Choose an outside sidewalk with a checked connection to a Yard entrance."}
            return {**base, "status": "NO_LEGAL_ROUTE", "events": notices,
                    "gate_selection": selection,
                    "reason": "No verified Yard entry route satisfies the available schedules, notices and walking conditions."}
        selected = min(candidates, key=lambda name: (candidates[name]["distance_m"], name))
        selection["gate"] = selected
        reason = f"Shortest verified public entry route via {selected}."
        if restriction:
            reason = f"Dexter Gate is outside the posted winter entry list. {reason}"
        return {**candidates[selected], "building": YARD_ENTRY, "gate_names": [selected],
                "gate_selection": selection, "reason": reason}

    def east_river_cut(self, data, state, status, origin):
        graph = self.nav.graph
        if not getattr(graph, "east_river_arcs", ()) or not state.closed_arcs or self.native_step_free(data):
            return None
        start = origin.street() if origin is not None else graph.bind(float(data["x"]), float(data["y"]))
        if start is None:
            return None
        blocked = state.closed_arcs.intersection(graph.toward_seam(start))
        if not blocked:
            return None
        here = start.node is None and all(edge in state.closed_arcs for _, _, edge in start.seeds)
        message = ("The selected segment is restricted. Choose a nearby open walking path."
                   if here else "A restriction blocks the mapped walking connection from this river-side start.")
        return {"status": "NO_LEGAL_ROUTE", "reason": message, "east_river_restriction": True,
                "events": [event for event in status["events"]
                           if blocked.intersection(event.get("native_arc_ids", ()))]}

    def plan_yard_gate(self,data,state,status,now,*,origin=None,check_window=True):
        via_morgan = data["building"] == "morgan_gate"
        gate_name, list_name, poi = ("Morgan Gate","Widener",139) if via_morgan else ("Solomon Gate","Solomon",134)
        osm_gate = {
            WADSWORTH_TARGET: (WADSWORTH_NAME, WADSWORTH_POI, WADSWORTH_NODES[0], WADSWORTH_IDENTITY, self.wadsworth_gate),
            JOHNSTON_TARGET: (JOHNSTON_NAME, JOHNSTON_POI, JOHNSTON_NODES[0], JOHNSTON_IDENTITY, self.johnston_gate),
        }.get(data["building"])
        if osm_gate:
            gate_name, poi, anchor, identity_source, crossing = osm_gate
            list_name = GATE_LIST_NAMES[gate_name]
        arrival_label = "Yard-side junction" if via_morgan else "Yard-side threshold"
        gate = status["yard_access"]
        active_conflict = any(c.scope=="yard_entry" for c in state.events)
        base = {"building":data["building"],"source_status":status,"events":status["events"]}
        if data["identity"] not in YARD_ACCESS_PROFILES:
            raise ValueError("Unknown access profile")
        direct = self.gate_notices(status,data["building"])
        if direct and check_window:
            closed = any(item["scope"]=="gate" and item["start"] and item["phase"] != "stale_pending_release"
                         for item in direct)
            return {**base,"status":"GATE_CLOSED" if closed else "GATE_ACCESS_UNCERTAIN",
                    "reason":f"A notice affects {gate_name} or its walking approach.","events":direct}
        if (not self.surveyed or active_conflict or not gate or not gate["public_access_posted"]
                or list_name not in gate["entry_gates"]
                or via_morgan and not self.surveyed.morgan_gate
                or osm_gate and crossing is None):
            return {**base,"status":"GATE_ACCESS_UNCERTAIN",
                    "reason":"The reviewed public entry schedule and the mapped gate connection must both apply."}
        if osm_gate:
            result = self.plan_reviewed_osm_gate(data, state, status, now, base, origin,
                                                 gate_name, poi, anchor, identity_source, crossing,
                                                 check_window=check_window)
            # The building planner checks the gate and the whole walk before selecting this prefix.
            if direct and not check_window and result["status"] == "ROUTE":
                result["deferred_gate_notices"] = direct
            return result
        target = self.surveyed.morgan_threshold if via_morgan else self.surveyed.yard_threshold
        route = self.surveyed.walk_from_map(
            float(data["x"]),float(data["y"]),target,state.closed_arcs,
            self.nav.theatre if state.active_candidate_area else None,
            feeder=gate_name,allow_solomon=not via_morgan,allow_morgan=via_morgan,
            native_step_free=self.native_step_free(data), origin=origin)
        if route is None:
            if cut := self.east_river_cut(data, state, status, origin):
                return {**base, **cut}
            return {**base,"status":"UNKNOWN_START",
                    "reason":f"No checked walking connection to {gate_name} from this map point."}
        line = route.route
        arrival = now+timedelta(seconds=route.meters/WALKING_METRES_PER_SECOND)
        legs = self.surveyed.entry_legs(route)
        window_conflict, gate_check = self.gate_window_check(legs,status,now)
        impacts, next_check = self.upcoming_route_check(line,status["upcoming"],now,native_arcs=route.native_arc_ids)
        if window_conflict:
            return {**base,"status":"RESTRICTION_DURING_WALK",**window_conflict}
        if impacts:
            east = getattr(self.nav.graph, "east_river_arcs", frozenset())
            return {**base,"status":"RESTRICTION_DURING_WALK",
                    "reason":"A planned closure may affect this walk.","events":[impacts],
                    **({"east_river_restriction": True} if east.intersection(impacts.get("native_arc_ids", ())) else {})}
        crossing_edges = self.surveyed.morgan_gate if via_morgan else self.surveyed.unaudited_gate
        crossings = sorted(crossing_edges.intersection(route.campus_path.edges))
        guidance = {**base,"status":"ROUTE",**route.api_fields(),"gate_arc_ids":crossings,"gate_legs":legs,
                "door":{"node":poi,"map_object":poi,"label":f"{gate_name} · {arrival_label}",
                        "point":self.surveyed.morgan_location if via_morgan else self.surveyed.gate_location,
                        "source":gate["source"]},
                "arrival_scope":"yard_threshold","stairs_on_route":self.native_stairs(route),
                "reason":f"{gate_name} is listed for public entry in the reviewed winter schedule.",
                "permission_verified_at_site":False,
                "arrival_estimate_local":arrival.isoformat()}
        recheck = min((value for value in (next_check, gate_check) if value is not None), default=None)
        if recheck is not None:
            guidance["revalidate_at"] = recheck.isoformat()
        return guidance

    def plan_reviewed_osm_gate(self, data, state, status, now, base, origin,
                               gate_name, poi, anchor, identity_source, crossing, *, check_window=True):
        if data.get("step_free") is True:
            return {**base, "status": "GATE_ACCESS_UNCERTAIN",
                    "reason": f"Step-free access at {gate_name} has not been verified."}
        graph = self.nav.graph
        raw = float(data["x"]), float(data["y"])
        start = graph.bind(*raw) if origin is None else origin.street()
        if not start or any(self.surveyed.yard_area.covers(Point(p)) for p in (raw, start.point)):
            return {**base, "status": "UNKNOWN_START", "reason": "Choose an outside mapped sidewalk."}
        if crossing.overlapping_arcs & state.closed_arcs:
            return {**base, "status": "NO_LEGAL_ROUTE", "reason": f"A restriction affects the {gate_name} crossing."}
        closed = state.closed_arcs | self.surveyed.native_outside_only
        if state.active_candidate_area:
            closed |= self.nav.theatre_arcs
        prefix = graph.search(start, {anchor}, closed, astar=True)
        if prefix is None:
            return {**base, "status": "NO_LEGAL_ROUTE", "reason": f"No mapped route to the {gate_name} approach."}
        line = graph.geometry(start, prefix) + list(crossing.points[1:])
        meters = prefix.meters + crossing.meters
        legs = [{"gate": gate_name, "begin_m": prefix.meters, "end_m": meters}]
        result = {**base, "status": "ROUTE", "route": line, "start": start.point,
                  "click_gap_m": start.gap_m, "distance_m": meters, "native_arc_ids": prefix.edges,
                  "arc_ids": (), "gate_arc_ids": (), "gate_legs": legs, "gate_names": [gate_name],
                  "reviewed_osm_gate": crossing.public_record(), "step_free_unverified": True,
                  "network_source": f"OpenStreetMap sidewalks and reviewed {gate_name} crossing",
                  "door": {"node": poi, "map_object": poi, "source": identity_source,
                           "label": f"{gate_name} · Yard-side path", "point": crossing.points[-1]},
                  "arrival_scope": "yard_threshold", "permission_verified_at_site": False,
                  "stairs_on_route": sum(graph.arcs[edge].stairs for edge in prefix.edges),
                  "arrival_estimate_local": (now + timedelta(seconds=meters / WALKING_METRES_PER_SECOND)).isoformat(),
                  "reason": f"{gate_name} is listed for public entry in the reviewed winter schedule."}
        if not check_window:
            return result
        gate_conflict, gate_check = self.gate_window_check(legs, status, now)
        if gate_conflict:
            return {**base, "status": "RESTRICTION_DURING_WALK", **gate_conflict}
        conflict, route_check = self.upcoming_route_check(
            line, status["upcoming"], now, native_arcs=crossing.overlapping_arcs.union(prefix.edges)
        )
        if conflict:
            return {**base, "status": "RESTRICTION_DURING_WALK", "events": [conflict],
                    "reason": "A planned closure may affect this walk."}
        deadline = min((t for t in (gate_check, route_check) if t is not None), default=None)
        if deadline is not None:
            result["revalidate_at"] = deadline.isoformat()
        return result
