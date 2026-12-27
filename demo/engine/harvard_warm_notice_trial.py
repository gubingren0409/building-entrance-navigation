"""Replay recorded official notice bytes through the normal warm refresh path."""
import argparse
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, time, timedelta
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, sleep
from urllib.error import HTTPError
from urllib.parse import urlsplit
from unittest.mock import patch

import harvard_discovery
import harvard_live as app
from harvard_notices import at, NY


ACTIVE = datetime(2026, 10, 1, 10, 0, tzinfo=NY)
LATE_ACTIVE = ACTIVE.replace(hour=14, minute=59, second=45)
ENDED = ACTIVE.replace(hour=15, minute=1)
ORIGIN = 7628615011
INDEX = app.INDEXES[0]


class ArchivedResponse(BytesIO):
    def __init__(self, body, url):
        super().__init__(body)
        self.url = url
        self.headers = Message()
        self.headers["Content-Type"] = "text/html; charset=utf-8"


class RecordedNotice:
    def __init__(self, args, database):
        self.clock = ACTIVE - timedelta(seconds=20)
        self.receipt = json.loads((args.crosswalks / "e06_receipt.json").read_bytes())
        self.body = (args.crosswalks / (self.receipt["text"].removesuffix(".txt") + ".html")).read_bytes()
        if sha256(self.body).hexdigest() != self.receipt["sha256"]:
            raise ValueError("Official archive and receipt differ")
        self.spec = {"id": "E06", "url": self.receipt["url"]}
        self.calendar = {"id": "D01", "url": app.HOURS_URL}
        self.walk = app.LiveNavigation(campus_sources=args.campus,
                                       crosswalk_network=args.crosswalks / "brattle_reviewed_osm.json",
                                       jfk_network=args.jfk, yard_connector=args.yard, jfk_detour=args.detour,
                                       notice_state_path=database)
        day = ACTIVE.date()
        old = self.walk.yard_policy
        self.policy = replace(old, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                              public_from=day, public_through=day, observed=day,
                              data={**old.data, "status_basis": "Controlled Yard access during the archival replay."})
        self.walk.sources = [self.calendar, self.spec]
        self.walk.accept_refresh((self.open_calendar(), {**self.spec, "status": "UNAVAILABLE", "checked_at": self.clock,
                                                         "error": "Closure archive not delivered in this replay stage"}))
        x, y = self.walk.nav.graph.positions[ORIGIN]
        self.query = {"x": x, "y": y, "building": "widener", "identity": "harvard_id", "step_free": False}
        self.official_received_at = None
        self.source_mode = "archive"
        self.discover_release = None
        self.discovery_entered = Event()
        self.original_check = app.check_source

    def open_calendar(self):
        day = self.clock.date()
        return {**self.calendar, "status": "FETCHED", "checked_at": self.clock, "claims": [],
                "calendar": (day, {"widener": [(at(day, time(6)), at(day, time(22)))]})}

    def check(self, source):
        if source["id"] == "D01":
            return self.open_calendar()
        return self.original_check(source)

    def get_response(self, request, **_):
        assert request.full_url == self.spec["url"]
        if self.source_mode == "outage":
            raise HTTPError(request.full_url, 503, "Controlled retrieval failure", None, None)
        self.official_received_at = perf_counter()
        return ArchivedResponse(self.body, request.full_url)

    def discover(self, spec):
        self.discovery_entered.set()
        if self.discover_release is not None and not self.discover_release.wait(8):
            raise TimeoutError("Discovery fixture did not release")
        return {"id": spec[0], "url": spec[1], "status": "FETCHED", "checked_at": self.clock, "claims": []}, []

    @contextmanager
    def transport(self):
        owner = self

        class ReplayClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return owner.clock.astimezone(tz) if tz is not None else owner.clock.replace(tzinfo=None)

        with patch.object(app, "datetime", ReplayClock), patch.object(app, "urlopen", self.get_response), \
                patch.object(app, "check_source", self.check), patch.object(app, "discover", self.discover), \
                patch.object(app, "INDEXES", (INDEX,)), patch.object(self.walk.yard_review, "load", return_value=self.policy):
            yield

    def route(self):
        return self.walk.plan(self.query, now=self.clock)


class DiscoveredRecordedNotice(RecordedNotice):
    """Serve the archived bytes through a controlled new DPW index and article URL."""

    def __init__(self, args, database):
        super().__init__(args, database)
        url = INDEX[1] + "/2026/10/controlled-brattle-closure-replay"
        self.spec = {"id": "notice-" + sha256(url.encode()).hexdigest()[:10], "url": url}
        self.walk.sources = [self.calendar]
        self.listed = True
        self.article_fetches = 0

    def get_response(self, request, **kwargs):
        self.article_fetches += 1
        return super().get_response(request, **kwargs)

    def get_index(self, request, **_):
        assert request.full_url == INDEX[1]
        detail = "/Departments/publicworks/News/detail?path=/sitecore/content/home" + urlsplit(self.spec["url"]).path
        index = f'<a href="{detail}">Temporary Super Crosswalks Closed</a>' if self.listed else "<p>No matching news</p>"
        return ArchivedResponse(index.encode(), request.full_url)

    def discover(self, spec):
        self.discovery_entered.set()
        with patch.object(harvard_discovery, "urlopen", self.get_index), patch.object(harvard_discovery, "datetime", app.datetime):
            return harvard_discovery.discover(spec)


def measure(args, delay, expedited):
    with TemporaryDirectory(prefix="harvard-warm-e06-") as folder:
        fixture = RecordedNotice(args, Path(folder) / "state.sqlite3")
        started, released = Event(), Event()
        fixture.discover_release = released
        outcomes = []
        before_at = perf_counter()

        def refresh():
            started.set()
            fixture.walk.refresh(early_active_crosswalk=expedited)
            outcomes.append(perf_counter())

        worker = Thread(target=refresh)
        try:
            with fixture.transport():
                before = fixture.route()
                assert before["status"] == "ROUTE" and fixture.walk.nav.brattle_arcs.intersection(before["native_arc_ids"])
                fixture.clock = ACTIVE
                worker.start()
                assert started.wait(1) and fixture.discovery_entered.wait(1)
                source_until = perf_counter() + 2
                while fixture.official_received_at is None and perf_counter() < source_until:
                    sleep(.001)
                assert fixture.official_received_at is not None
                until = fixture.official_received_at + delay
                seen = None
                while True:
                    if perf_counter() >= until:
                        released.set()
                    current = fixture.route()
                    json.dumps(current, ensure_ascii=False, allow_nan=False)
                    if current["source_status"]["restriction_lines"]:
                        seen = (perf_counter() - fixture.official_received_at, released.is_set(), current)
                        break
                    if perf_counter() > until + 2:
                        raise TimeoutError("No accepted closure became visible")
                    sleep(.004)
                remaining = until - perf_counter()
                if remaining > 0:
                    sleep(remaining)
                released.set()
                worker.join(3)
                assert outcomes and seen and not worker.is_alive()
                final = fixture.route()
                assert final["status"] == seen[2]["status"] == "ROUTE"
                assert final["route"] == seen[2]["route"] and not fixture.walk.nav.brattle_arcs.intersection(final["native_arc_ids"])
                assert final["door"]["node"] == before["door"]["node"]
                seen_s, after_discovery, during = seen
                return {"delay_s": delay, "early": expedited, "receipt_to_detour_s": seen_s,
                        "discovery_released_before_detour": after_discovery,
                        "full_refresh_s": outcomes[0] - fixture.official_received_at,
                        "preparation_and_replay_s": perf_counter() - before_at,
                        "start_route_m": before["distance_m"], "detour_m": during["distance_m"],
                        "before_arcs": before["native_arc_ids"], "detour_arcs": final["native_arc_ids"],
                        "door": final["door"]["node"], "archived_sha256": fixture.receipt["sha256"]}
        finally:
            released.set()
            if worker.ident is not None:
                worker.join(8)
            if not worker.is_alive():
                fixture.walk.notice_state.close()


def group(values):
    q = quantiles(values, n=100, method="inclusive")
    return {"count": len(values), "p50_s": median(values), "p95_s": q[94]}


def main(args):
    runs, summary = [], {}
    for delay in (.10, .25, .60):
        by_arm = {"wait": [], "early": []}
        for trial in range(args.repeats):
            pair = [measure(args, delay, fast) for fast in ((False, True) if trial % 2 == 0 else (True, False))]
            baseline, improved = sorted(pair, key=lambda v: v["early"])
            assert baseline["detour_arcs"] == improved["detour_arcs"] and baseline["door"] == improved["door"]
            by_arm["wait"].append(baseline["receipt_to_detour_s"])
            by_arm["early"].append(improved["receipt_to_detour_s"])
            runs.append({"trial": trial, "full_batch": baseline, "early_closure": improved})
        summary[str(delay)] = {label: group(values) for label, values in by_arm.items()}
        print(delay, summary[str(delay)], flush=True)
    return {"source_delivery_time_and_delay_controlled": True, "replay_clock": ACTIVE.isoformat(),
            "library_hours_and_yard_access_controlled": True, "summary": summary, "pairs": runs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("crosswalks", "campus", "jfk", "yard", "detour", "output"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--repeats", type=int, default=6)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("At least two paired trials per delay are required")
    result = main(args)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
