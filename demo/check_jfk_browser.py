"""Check JFK map clicks, controlled library approaches, and an inland cut."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from start import Handler, LAUNCH_DIR, LiveNavigation, ThreadingHTTPServer
from harvard_jfk_extension import APPROACHES, INLAND_CROSSING
from harvard_notices import NY


def verify(walking, url, out, executable, controlled):
    graph = walking.nav.graph
    center = graph.jfk_view_center
    out.mkdir(exist_ok=True, parents=True)
    tested = []
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=executable)

        def check(seed, destination):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/walk", wait_until="domcontentloaded")
            page.get_by_role("button", name="Show JFK riverfront approaches").click()
            page.wait_for_function("document.querySelector('#sources').children.length > 0")
            page.select_option("#destination", destination)
            page.select_option("#identity", "harvard_id" if controlled else "visitor")
            bounds = page.locator("#campus").bounding_box()
            factor = min(bounds["width"] / 438, bounds["height"] / 375)
            point = graph.positions[seed]
            page.locator("#campus").click(position={"x": bounds["width"] / 2 + (point[0]-center[0])*factor,
                                                   "y": bounds["height"] / 2 - (point[1]-center[1])*factor})

            def plan(response):
                return urlsplit(response.url).path == "/walk/plan" and response.ok

            page.locator("#step-free").uncheck()
            with page.expect_response(plan) as routed:
                page.get_by_role("button", name="Start walking directions").click()
            result = routed.value.json()
            assert result["status"] == "ROUTE" and result["jfk_approach"]["field_access_verified"] is False, result
            native = result.get("native_arc_ids", result.get("arc_ids", ()))
            assert graph.jfk_arcs.intersection(native) and not errors
            if seed == 7628877404:
                assert graph.by_way[INLAND_CROSSING].intersection(native), result
            page.get_by_text("Mapped inland JFK approach", exact=False).wait_for()
            if destination in {"morgan_gate", "houghton"}:
                page.screenshot(path=out / f"{seed}_{destination}.png", full_page=True)
            with page.expect_response(plan) as checked:
                page.locator("#step-free").check()
            inaccessible = checked.value.json()
            assert inaccessible["status"] in {"ENTRANCE_UNAVAILABLE", "UNKNOWN_CONNECTION", "NO_LEGAL_ROUTE", "UNKNOWN_START"}, inaccessible
            if not controlled:
                assert "Step-free" in inaccessible["reason"], inaccessible
            tested.append({"seed": seed, "destination": destination, "route": result, "step_free": inaccessible})

            if controlled and seed == 7628877404 and destination == "houghton":
                with page.expect_response(plan) as restored_mode:
                    page.locator("#step-free").uncheck()
                assert restored_mode.value.json()["status"] == "ROUTE"
                with page.expect_response(plan) as cut:
                    walking.cut = True
                assert cut.value.json()["status"] != "ROUTE", cut.value.json()
                page.locator("#walking-steps").wait_for(state="hidden")
                with page.expect_response(plan) as restored:
                    walking.cut = False
                assert restored.value.json()["route"] == result["route"], restored.value.json()
                tested[-1]["controlled_jfk_cut"] = cut.value.json()
                tested[-1]["restored_after_cut"] = restored.value.json()
            assert not errors, errors
            page.close()

        for seed in APPROACHES:
            for name in (("lamont", "widener", "houghton") if controlled else ("morgan_gate", "solomon_gate")):
                check(seed, name)
        browser.close()
    result = {"url": url, "test_utc": datetime.now(NY).isoformat(), "controlled_library_hours": controlled,
              "map_version": graph.version, "tested": tested}
    (out / "jfk_browser.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for entry in tested:
        print(entry["seed"], entry["destination"], entry["route"]["distance_m"], entry["step_free"]["status"])


class ControlledJFK(LiveNavigation):
    cut = False
    clock = datetime(2026, 12, 25, 16, 0, tzinfo=NY)

    def plan(self, data, *, now=None):
        return super().plan(data, now=now or self.clock)

    def snapshot(self, now=None):
        state, status = super().snapshot(now or self.clock)
        if self.cut:
            state = replace(state, closed_arcs=state.closed_arcs | self.nav.graph.by_way[INLAND_CROSSING])
            status = {**status, "revision": sha256((status["revision"] + "controlled inland cut").encode()).hexdigest()}
        return state, status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--url", help="Check the locally running preview with its actual sources")
    args = parser.parse_args()
    args.campus, args.crosswalk, args.jfk, args.output = ((LAUNCH_DIR / p).resolve()
                                                         for p in (args.campus, args.crosswalk, args.jfk, args.output))
    walking = ControlledJFK(campus_sources=args.campus, crosswalk_network=args.crosswalk, jfk_network=args.jfk)
    if args.url:
        verify(walking, args.url, args.output, args.chromium, False)
    else:
        start = walking.clock
        hours = {name: [(start - timedelta(hours=2), start + timedelta(hours=6))]
                 for name in ("lamont", "widener", "houghton")}
        walking.accept_refresh(({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "checked_at": start,
                                 "status": "FETCHED", "claims": [], "calendar": (start.date(), hours)},))

        class TestHandler(Handler):
            def walking(self):
                return walking

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), TestHandler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                verify(walking, f"http://127.0.0.1:{server.server_port}", args.output, args.chromium, True)
            finally:
                server.shutdown()
                worker.join()
