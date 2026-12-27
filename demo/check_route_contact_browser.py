"""Compare loss and restoration of route-status contact in real Chromium."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def verify(evidence, baseline, output, chromium):
    from start import Handler, LiveNavigation, ThreadingHTTPServer
    from harvard_notices import NY

    output.mkdir(parents=True, exist_ok=False)
    initial = datetime(2026, 12, 25, 18, tzinfo=NY)
    navigation = LiveNavigation(
        campus_sources=evidence / "official_access_extended",
        crosswalk_network=evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
    )
    real_snapshot, real_plan = navigation.snapshot, navigation.plan
    navigation.snapshot = lambda: real_snapshot(initial)
    navigation.plan = lambda query: real_plan(query, now=initial)

    def calendar(open_building):
        periods = [(initial - timedelta(hours=1), initial + timedelta(hours=2))] if open_building else []
        navigation.accept_refresh(({
            "id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
            "checked_at": initial, "claims": (), "calendar": (initial.date(), {"widener": periods}),
        },))

    calendar(True)
    failed = Event()

    class TrialHandler(Handler):
        def walking(self):
            return navigation

        def do_GET(self):
            if urlsplit(self.path).path == "/walk/status" and failed.is_set():
                return self.send({"test": "controlled status endpoint outage"}, code=503)
            return super().do_GET()

        def log_message(self, *args):
            pass

    center = navigation.surveyed.graph.positions[navigation.surveyed.morgan_threshold]
    observations = {}
    with ThreadingHTTPServer(("127.0.0.1", 0), TrialHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as client:
                browser = client.chromium.launch(executable_path=chromium)
                pages, traces, errors, plans = {}, {}, [], {}
                for label in ("frozen", "candidate"):
                    page = pages[label] = browser.new_page(viewport={"width": 1430, "height": 950},
                                                          locale="en-US")
                    traces[label] = trace = []

                    def observe(res, trace=trace):
                        path = urlsplit(res.url).path
                        if path in {"/walk/status", "/walk/plan"}:
                            trace.append({"path": path, "http": res.status, "time": perf_counter()})

                    page.on("response", observe)
                    page.on("pageerror", lambda err: errors.append(str(err)))
                    if label == "frozen":
                        page.route("**/walk.js", lambda route: route.fulfill(
                            status=200, path=baseline, content_type="text/javascript; charset=utf-8"))
                    page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                    page.wait_for_function("document.querySelector('#sources').children.length > 0")
                    page.select_option("#destination", "widener")
                    page.select_option("#identity", "harvard_id")
                    bounds = page.locator("#campus").bounding_box()
                    scale = min(bounds["width"] / 438, bounds["height"] / 375)
                    point = {"x": bounds["width"] / 2 + (center[0] - 325720) * scale,
                             "y": bounds["height"] / 2 - (center[1] - 4693440) * scale}
                    page.locator("#campus").click(position=point)
                    with page.expect_response(lambda res: urlsplit(res.url).path == "/walk/plan") as plan:
                        page.get_by_role("button", name="Start walking directions").click()
                    plans[label] = plan.value.json()
                    assert plans[label]["status"] == "ROUTE", plans[label]
                    page.wait_for_function("document.querySelector('#arrival img')?.naturalWidth > 0")

                frozen, candidate = pages["frozen"], pages["candidate"]
                counters = {"route_reused", "search_expanded"}
                old_plan, new_plan = plans["frozen"], plans["candidate"]
                differences = {
                    key: [old_plan.get(key), new_plan.get(key)] for key in old_plan.keys() | new_plan.keys()
                    if key not in counters and old_plan.get(key) != new_plan.get(key)
                }
                assert not differences, json.dumps(differences, default=str)[:4500]
                assert datetime.fromisoformat(plans["candidate"]["revalidate_at"]) > initial + timedelta(minutes=10)
                observations["initial_plan"] = plans["candidate"]

                def status_reply(page, code=200):
                    return page.expect_response(
                        lambda res: urlsplit(res.url).path == "/walk/status" and res.status == code)

                def post_count(label):
                    return sum(row["path"] == "/walk/plan" for row in traces[label])

                healthy_started = perf_counter()
                for _ in range(7):
                    with status_reply(candidate):
                        pass
                assert perf_counter() - healthy_started > 12
                assert candidate.locator("#walking-steps").is_visible()
                assert [post_count(label) for label in pages] == [1, 1]
                observations["healthy"] = {"seconds": perf_counter() - healthy_started,
                                           "plan_counts": [post_count(label) for label in pages]}

                with status_reply(candidate, 503):
                    failed.set()
                assert candidate.locator("#walking-steps").is_visible()
                with status_reply(candidate):
                    failed.clear()
                assert candidate.locator("#walking-steps").is_visible()
                assert [post_count(label) for label in pages] == [1, 1]

                paused = candidate.get_by_text("Directions paused", exact=True)

                def outage():
                    started = perf_counter()
                    failed.set()
                    paused.wait_for(timeout=16000)
                    elapsed = perf_counter() - started
                    assert 8 < elapsed < 14, elapsed
                    assert not candidate.locator("#walking-steps").is_visible()
                    assert not candidate.locator("#arrival img").count()
                    assert frozen.locator("#walking-steps").is_visible()
                    assert frozen.locator("#arrival img").is_visible()
                    return elapsed

                observations["contact_lost_seconds"] = outage()
                candidate.screenshot(path=output / "directions_paused.png")
                frozen.screenshot(path=output / "frozen_directions_during_outage.png")
                with candidate.expect_response(lambda res: urlsplit(res.url).path == "/walk/plan") as recheck:
                    failed.clear()
                recovered = recheck.value.json()
                assert {k: v for k, v in recovered.items() if k not in counters} == {
                    k: v for k, v in new_plan.items() if k not in counters
                }
                candidate.locator("#walking-steps").wait_for(state="visible")
                assert [post_count(label) for label in pages] == [1, 2]
                observations["same_revision_recovery"] = recovered["status"]

                with status_reply(candidate):
                    pass
                observations["second_contact_lost_seconds"] = outage()
                calendar(False)
                with candidate.expect_response(lambda res: urlsplit(res.url).path == "/walk/plan") as closure:
                    failed.clear()
                closed = closure.value.json()
                assert closed["status"] == "BUILDING_CLOSED"
                candidate.get_by_text("Library closed", exact=True).wait_for()
                assert not candidate.locator("#walking-steps").is_visible()
                candidate.screenshot(path=output / "closed_after_contact_returns.png")
                assert not errors, errors
                observations["changed_revision_recovery"] = closed
                observations["requests"] = traces
                browser.close()
        finally:
            server.shutdown()
    observations["controls"] = ["frozen server timeline and library hours", "HTTP 503 on the status endpoint only",
                                "no changed physical access claimed"]
    observations["baseline_sha256"] = sha256(baseline.read_bytes()).hexdigest()
    (output / "receipt.json").write_text(json.dumps(observations, indent=2), encoding="utf-8")
    print("Verified loss and recheck of route status in both real Chromium pages.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    verify(args.evidence, args.baseline, args.output, args.chromium)
