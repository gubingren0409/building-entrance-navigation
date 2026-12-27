"""Durable state for official road and access notices in the local walking service."""
from contextlib import closing
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from harvard_crosswalk_network import CROSSWALK_SOURCE_URLS, DISCOVERED_BRATTLE, brattle_scope
from harvard_discovery import discovered_notice_id
from harvard_navigation import encode_claim
from harvard_notice_archive import initialize_archive, record_archive
from harvard_notices import Claim, NY
from harvard_public_yard import VISITOR_SOURCE_ID, VISITOR_URL, valid_visit_period
from harvard_yard_publisher import YARD_SCHEDULE_ID, YARD_SCHEDULE_URL, valid_yard_gate_window


STATE_VERSION = 5
ACCEPTED_NOTICE_STATES = frozenset({"FETCHED", "PARTIAL_UPDATE"})
CROSSWALK_REVIEW_REQUIRED = "CROSSWALK_REVIEW_REQUIRED"
COLUMNS = ("id", "url", "status", "title", "discovered", "discovered_by_dpw", "hash", "section_count",
           "visit_public_window", "yard_gate_window")


def reviewed_watch_id(url):
    return "reviewed-source-" + sha256(url.encode()).hexdigest()


def official_url(value):
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    return (parsed.scheme == "https" and not parsed.username and not parsed.password
            and any(host == suffix or host.endswith("." + suffix) for suffix in ("harvard.edu", "cambridgema.gov")))


def instant(value):
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("An official observation lacks a time zone")
    return timestamp.astimezone(NY)


def decode_claim(value, source):
    row = dict(value)
    if row["source"] != source:
        raise ValueError("A recovered claim has a different source")
    for key in ("observed_at", "published_at", "start", "end"):
        row[key] = instant(row[key]) if row[key] is not None else None
    row["rain_date"] = date.fromisoformat(row["rain_date"]) if row["rain_date"] else None
    row["gates"] = tuple(row["gates"])
    return Claim(**row)


def observation_row(row):
    result = {**{key: row[key] for key in COLUMNS if key in row},
              "checked_at": row["checked_at"].isoformat(),
              "claims": [encode_claim(claim) for claim in row["claims"]]}
    if row.get("retained_claims"):
        result["retained_claims"] = [[checked.isoformat(), encode_claim(claim)]
                                     for checked, claim in row["retained_claims"]]
    if row.get("crosswalk_disputed_windows"):
        result["crosswalk_disputed_windows"] = [encode_claim(claim) for claim in row["crosswalk_disputed_windows"]]
    return result


def valid_crosswalk_review(claim, row):
    return (CROSSWALK_SOURCE_URLS.get(row["id"]) == row["url"] == claim.source
            and claim.key == "crosswalks:crosswalk" and claim.target == "crosswalks"
            and (claim.action, claim.scope, claim.mode, claim.phase, claim.precision)
            == ("CLOSE", "crosswalk", "foot", "announced", "minute")
            and claim.permission is None and not claim.gates and claim.observed_at is not None
            and claim.start is not None and claim.end is not None and claim.start < claim.end
            and claim.start.date() == claim.end.date() and claim.observed_at < claim.end)


def valid_discovered_binding(claim, row, checked):
    if claim.target != DISCOVERED_BRATTLE:
        return True
    return (row.get("discovered") is True and row.get("discovered_by_dpw") is True
            and row["id"] == discovered_notice_id(row["url"])
            and brattle_scope(claim.source, claim.target, claim.scope, claim.mode, claim.action)
            and claim.key == "crosswalks:crosswalk" and claim.phase == "announced" and claim.precision == "minute"
            and claim.permission is None and not claim.gates and claim.observed_at == checked
            and claim.start is not None and claim.end is not None and claim.start < claim.end
            and claim.start.date() == claim.end.date())


def make_payload(observations, releases):
    saved = [observation_row(row) for key, row in sorted(observations.items())
             if key != "D01" and official_url(row.get("url", ""))
             and (row["claims"] or row.get("crosswalk_disputed_windows") or key == reviewed_watch_id(row["url"]) or key == VISITOR_SOURCE_ID
                  or (key == YARD_SCHEDULE_ID and "yard_gate_window" in row))]
    schema = 1
    if any(row.get("retained_claims") for row in saved):
        schema = 2
    if any(row["id"] == VISITOR_SOURCE_ID for row in saved):
        schema = 3
    if any("yard_gate_window" in row for row in saved):
        schema = 4
    if any("crosswalk_disputed_windows" in row for row in saved):
        schema = STATE_VERSION
    return json.dumps({
        "schema": schema,
        "observations": saved,
        "releases": [
            {"restriction": list(key),
             "windows": [[start.isoformat(), end.isoformat() if end else None, observed.isoformat(), source]
                         for (start, end), (observed, source) in windows.items() if official_url(source)]}
            for key, windows in releases.items() if official_url(key[0])
        ],
    }, ensure_ascii=False, separators=(",", ":"))


def decode_payload(raw):
    data = json.loads(raw)
    if data["schema"] not in {1, 2, 3, 4, STATE_VERSION}:
        raise ValueError("Unsupported official notice state schema")
    observations = {}
    for row in data["observations"]:
        review_only = row["status"] == CROSSWALK_REVIEW_REQUIRED
        if (row["id"] == "D01" or (not review_only and row["status"] not in ACCEPTED_NOTICE_STATES)
                or not official_url(row["url"])):
            raise ValueError("A recovered observation has an invalid source")
        if row["id"] == VISITOR_SOURCE_ID and (
            data["schema"] < 3 or row["url"] != VISITOR_URL or row["status"] != "FETCHED" or row["claims"]
            or "visit_public_window" not in row or not valid_visit_period(row["visit_public_window"])
            or not isinstance(row.get("hash"), str) or len(row["hash"]) != 64
        ):
            raise ValueError("A recovered visiting observation has invalid evidence")
        if "yard_gate_window" in row and (
            data["schema"] < 4 or row["id"] != YARD_SCHEDULE_ID or row["url"] != YARD_SCHEDULE_URL
            or row["status"] != "FETCHED" or row["claims"] or not valid_yard_gate_window(row["yard_gate_window"])
            or not isinstance(row.get("hash"), str) or len(row["hash"]) != 64
        ):
            raise ValueError("A recovered Yard gate observation has invalid evidence")
        checked = instant(row["checked_at"])
        claims = [decode_claim(claim, row["url"]) for claim in row["claims"]]
        retained = [(instant(when), decode_claim(claim, row["url"])) for when, claim in row.get("retained_claims", ())]
        reviews = tuple(decode_claim(claim, row["url"]) for claim in row.get("crosswalk_disputed_windows", ()))
        if (review_only and (claims or retained or not reviews)
                or "crosswalk_disputed_windows" in row and (data["schema"] < 5 or not reviews)
                or any(not valid_crosswalk_review(claim, row) for claim in reviews)):
            raise ValueError("A recovered crossing review has an invalid publisher or window")
        if (bool(retained) != (row["status"] == "PARTIAL_UPDATE") or
                retained and data["schema"] < 2 or
                any(when.timestamp() > checked.timestamp() for when, _ in retained)):
            raise ValueError("A recovered restriction has an invalid source observation")
        if any(not valid_discovered_binding(claim, row, when)
               for when, claim in (*retained, *((checked, claim) for claim in claims))):
            raise ValueError("A recovered crossing lacks its reviewed publisher binding")
        observations[row["id"]] = {
            **row, "checked_at": checked,
            "claims": claims,
            **({"retained_claims": retained} if retained else {}),
            **({"crosswalk_disputed_windows": reviews, "crosswalk_schedule_review": True} if reviews else {}),
        }
    releases = {}
    for row in data["releases"]:
        parts = row["restriction"]
        if len(parts) != 12 or not official_url(parts[0]):
            raise ValueError("An invalid restriction version was recovered")
        key = (*parts[:-1], tuple(parts[-1]))
        windows = {}
        for start, end, observed, source in row["windows"]:
            begins, checked = instant(start), instant(observed)
            finishes = instant(end) if end else None
            if (not official_url(source) or urlsplit(source).hostname != urlsplit(parts[0]).hostname
                    or checked < begins or finishes is not None and not checked < finishes):
                raise ValueError("A recovered release has an invalid evidence interval")
            windows[begins, finishes] = checked, source
        releases[key] = windows
    return observations, releases


class NoticeState:
    def __init__(self, path, *, capture_brattle=False):
        self.path = Path(path).resolve()
        self.capture_brattle = capture_brattle
        self.archive_warning = False
        self.reader = None
        self.read_version = None
        self.read_cache = ({}, {})

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    @staticmethod
    def _read(connection):
        row = connection.execute("SELECT payload FROM notice_state WHERE id = 1").fetchone()
        return decode_payload(row[0]) if row else ({}, {})

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS notice_state (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT NOT NULL)"
            )
            if self.capture_brattle:
                initialize_archive(connection)
            return self._read(connection)

    def read_latest(self):
        """Read changed state on one connection, serialized by LiveNavigation."""
        if self.reader is None:
            self.reader = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=2,
                                          check_same_thread=False)
        version = self.reader.execute("PRAGMA data_version").fetchone()[0]
        if version != self.read_version:
            self.read_cache = self._read(self.reader)
            self.read_version = version
        return self.read_cache

    def close(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = None
            self.read_version = None

    def merge(self, reconcile):
        """Reconcile against the latest completed write, then publish once."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous, releases = self._read(connection)
            checked, observations, releases = reconcile(previous, releases)
            if self.capture_brattle:
                connection.execute("SAVEPOINT publisher_evidence")
                try:
                    record_archive(connection, checked, previous, ACCEPTED_NOTICE_STATES)
                except (OSError, sqlite3.Error, ValueError):
                    connection.execute("ROLLBACK TO publisher_evidence")
                    self.archive_warning = True
                connection.execute("RELEASE publisher_evidence")
            payload = make_payload(observations, releases)
            connection.execute(
                "INSERT INTO notice_state VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload "
                "WHERE notice_state.payload != excluded.payload", (payload,),
            )
        return checked, observations, releases
