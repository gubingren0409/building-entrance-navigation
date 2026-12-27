"""Verify a live MassDOT display update while a controlled campus route is active."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from start import Handler, LiveNavigation, ThreadingHTTPServer
from harvard_notices import NY


def verify(args):
    walking = LiveNavigation(crosswalk_network=args.crosswalk_network, campus_sources=args.campus_sources,
                             jfk_network=args.jfk)
    time = datetime.now(NY)
    from_time = time - timedelta(minutes=1)
    until = time + timedelta(hours=2)
    policy = walking.yard_policy
    controlled_policy = replace(policy, start=from_time, end=until, public_from=from_time.date(),
                                public_through=until.date(), observed=from_time.date())
    walking.yard_review.load = lambda: controlled_policy
    walking.accept_refresh((
        {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
         "checked_at": time, "claims": [], "calendar": (time.date(), {"widener": [(from_time, until)]})},
    ))

    class TestHandler(Handler):
        def walking(self):
            return walking

        def log_message(self, *args):
            pass

    args.output.mkdir(parents=True, exist_ok=False)
    screenshot = args.output / "eliot_live_browser.png"
    with ThreadingHTTPServer(("127.0.0.1", 0), TestHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1410, "height": 900}, locale="en-US")
                errors, requests = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: requests.append(request.post_data_json)
                        if urlsplit(request.url).path == "/walk/plan" else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.wait_for_function("document.querySelector('#eliot-status').textContent.includes('Checking')")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                canvas = page.locator("#campus")
                bounds = canvas.bounding_box()
                x, y = walking.nav.graph.positions[7628615011]
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                canvas.click(position={"x": bounds["width"] / 2 + (x - 325720) * scale,
                                       "y": bounds["height"] / 2 - (y - 4693440) * scale})
                with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan") as planned:
                    page.get_by_role("button", name="Start walking directions").click()
                before = planned.value.json()
                assert before["status"] == "ROUTE", before
                assert before["source_status"]["regional_advisory"]["status"] == "CHECKING"
                request_count = len(requests)
                page.locator("#eliot-advisory summary").click()
                started = perf_counter()
                walking.refresh_regional_advisory()
                fetch_seconds = perf_counter() - started
                status = walking.snapshot()[1]
                advisory = status["regional_advisory"]
                assert advisory["status"] == "PUBLISHED_CLOSURE", advisory
                tunnel, = [feature for feature in advisory["map_features"] if feature["kind"] == "tunnel_core_candidate"]
                assert tunnel["way"] == 843894519 and len(tunnel["lonlat"]) == 3, tunnel
                page.get_by_text("MassDOT reports the north sidewalk", exact=False).wait_for(timeout=20000)
                assert page.locator("#eliot-source").get_attribute("href") == advisory["source"]
                assert page.locator("#eliot-detour").get_attribute("href") == advisory["official_detour"]
                assert "pedestrian detour in green" in page.locator("#eliot-guidance").text_content()
                assert status["revision"] == before["source_status"]["revision"]
                assert len(requests) == request_count
                after = json.loads(json.dumps(walking.plan(requests[0]), allow_nan=False))
                for key in ("status", "route", "distance_m", "door"):
                    assert after[key] == before[key], key
                graph_ids = {edge.way for edge in walking.nav.graph.arcs}
                assert not graph_ids.intersection(feature["way"] for feature in advisory["map_features"])
                page.screenshot(path=screenshot, full_page=True)
                page.locator("#eliot-advisory").screenshot(path=args.output / "eliot_advisory_detail.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()

    return {"checked_at": advisory["checked_at"], "live_official_advisory": advisory,
            "campus_calendar_and_yard_permissions": "CONTROLLED_FOR_ROUTE_ISOLATION", "fetch_seconds": fetch_seconds,
            "same_route_before_and_after": True, "extra_plan_requests": len(requests) - request_count,
            "route_distance_m": before["distance_m"], "route_revision": status["revision"],
            "browser_errors": errors, "screenshot_sha256": sha256(screenshot.read_bytes()).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk_network", type=Path)
    parser.add_argument("campus_sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--jfk", type=Path)
    args = parser.parse_args()
    result = verify(args)
    (args.output / "receipt.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(json.dumps({k: v for k, v in result.items() if k != "live_official_advisory"}))
