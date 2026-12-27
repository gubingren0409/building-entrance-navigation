"""Check browser expiry when a Yard entry or library arrival window will end."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def verify(campus, crosswalk, output, chromium, case, retry_plan=False):
    from start import Handler, LiveNavigation, ThreadingHTTPServer
    from harvard_live import WALKING_METRES_PER_SECOND
    from harvard_notices import NY

    gate = case == "gate"
    destination = "morgan_gate" if gate else "widener"
    initial = datetime(2027, 1, 3, 23, 54, tzinfo=NY) if gate else datetime(2026, 12, 25, 18, tzinfo=NY)
    boundary = datetime(2027, 1, 4, 0, 0, tzinfo=NY) if gate else initial + timedelta(minutes=8)
    periods = [(initial - timedelta(minutes=10), initial + timedelta(minutes=2)),
               (initial + timedelta(minutes=2), boundary)]

    class HistoricalNavigation(LiveNavigation):
        def snapshot(self, now=None):
            return super().snapshot(now or self.test_clock)

        def plan(self, data, *, now=None):
            return super().plan(data, now=now or self.test_clock)

        def set_clock(self, when):
            self.test_clock = when
            self.accept_refresh((
                {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
                 "checked_at": when, "claims": [], "calendar": (when.date(), {} if gate else {"widener": periods})},
            ))

    walking = HistoricalNavigation(campus_sources=campus, crosswalk_network=crosswalk / "brattle_reviewed_osm.json")
    walking.set_clock(initial)
    if gate:
        origin = walking.nav.graph.positions[7628615011]
    else:
        origin = walking.surveyed.graph.positions[walking.surveyed.morgan_threshold]

    class ReplayHandler(Handler):
        def walking(self):
            return walking

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 920}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.wait_for_function("document.querySelector('#sources').children.length > 0")
                page.select_option("#destination", destination)
                page.select_option("#identity", "visitor" if gate else "harvard_id")
                page.locator("#step-free").uncheck()
                bounds = page.locator("#campus").bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                click = {"x": bounds["width"] / 2 + (origin[0] - 325720) * scale,
                         "y": bounds["height"] / 2 - (origin[1] - 4693440) * scale}
                page.locator("#campus").click(position=click)

                def is_route(response):
                    return urlsplit(response.url).path == "/walk/plan" and response.ok

                if retry_plan:
                    errors_seen = []

                    def fail_first_plan(route):
                        if errors_seen:
                            route.continue_()
                            return
                        errors_seen.append(perf_counter())
                        route.fulfill(status=503, body="Controlled transient response")

                    page.route("**/walk/plan", fail_first_plan)
                with page.expect_response(is_route) as started:
                    page.get_by_role("button", name="Start walking directions").click()
                    if retry_plan:
                        page.get_by_text("Unable to refresh route", exact=True).wait_for()
                        assert not page.locator("#walking-steps").is_visible()
                first = started.value.json()
                assert first["status"] == "ROUTE", first
                if retry_plan:
                    assert len(errors_seen) == 1
                    page.locator("#walking-steps").wait_for(state="visible")
                    assert first["source_status"]["revision"] == walking.snapshot()[1]["revision"]
                    output.mkdir(parents=True, exist_ok=True)
                    retry_result = {"case": case, "controls": ["one HTTP 503 on POST /walk/plan", "clock held fixed"],
                                    "automatic_retry_seconds": perf_counter() - errors_seen[0],
                                    "status_recovered": first["status"], "revision": first["source_status"]["revision"],
                                    "distance_m": first["distance_m"]}
                    (output / f"{case}_plan_retry.json").write_text(json.dumps(retry_result, indent=2), encoding="utf-8")
                    print(retry_result)
                if gate:
                    assert first["gate_arc_ids"] and first["gate_legs"]
                    metres = max(leg["end_m"] for leg in first["gate_legs"])
                else:
                    assert first["source_status"]["calendar_closing_at"]["widener"] == boundary.isoformat()
                    metres = first["distance_m"]
                expected = boundary - timedelta(seconds=metres / WALKING_METRES_PER_SECOND)
                cutoff = datetime.fromisoformat(first["revalidate_at"])
                assert abs((cutoff - expected).total_seconds()) < .001, (cutoff, expected)
                clock = cutoff + timedelta(milliseconds=100)
                assert initial < cutoff < clock < boundary
                assert walking.snapshot(clock)[1]["revision"] == first["source_status"]["revision"]
                with page.expect_response(is_route) as rechecked:
                    walking.set_clock(clock)
                after = rechecked.value.json()
                expected_status = "RESTRICTION_DURING_WALK" if gate else "ARRIVAL_AFTER_CLOSE"
                assert after["status"] == expected_status, after
                assert after["source_status"]["revision"] == first["source_status"]["revision"]
                title = "Closure during estimated walk" if gate else "Closed at estimated arrival"
                page.locator("#route-summary").get_by_text(title, exact=True).wait_for()
                assert not page.locator("#walking-steps").is_visible() and not errors
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=output / f"{case}_expiration.png", full_page=True)
                evidence = {"case": case, "click_pixels": click, "before": first, "after": after,
                            "controlled_schedule": not gate, "controlled_clock": True,
                            "checked_policy": "Reviewed official public Yard policy" if gate else "Controlled library hours on real mapped path",
                            "window_end": boundary.isoformat(), "deadline": cutoff.isoformat(),
                            "seconds_before_window_end": (boundary - clock).total_seconds(), "page_errors": errors}
                (output / f"{case}_expiration.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
                print(case, first["distance_m"], expected_status, round(evidence["seconds_before_window_end"], 3))
                browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--case", choices=("gate", "library"), required=True)
    parser.add_argument("--retry-plan", action="store_true", help="Fail the first plan request and verify automatic recovery")
    args = parser.parse_args()
    verify(args.campus.resolve(), args.crosswalk.resolve(), args.output.resolve(), args.chromium, args.case, args.retry_plan)
