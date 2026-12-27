"""Observe a live city permit arrive during a real mapped Yard walk."""
import argparse
import json
from datetime import datetime
from pathlib import Path
from threading import Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright


NEAR_ORIGIN = 7628856069
OTHER_SIDE = 7628615112
EXPECTED_PERMIT = "1219790"


def verify(args):
    campus, crossings, jfk, yard, out = (getattr(args, key).resolve() for key in
                                         ("campus", "crosswalks", "jfk", "yard", "output"))
    # The legacy server entry point changes cwd.
    from start import Handler, ThreadingHTTPServer
    import harvard_live as live
    from harvard_notices import NY
    from harvard_public_yard import VISITOR_SOURCE_ID

    walk = live.LiveNavigation(campus_sources=campus, crosswalk_network=crossings, jfk_network=jfk, yard_connector=yard)
    spec = next(row for row in walk.sources if row["id"] == VISITOR_SOURCE_ID)
    visit = live.check_source(spec)
    assert visit["status"] == "FETCHED" and visit["visit_public_window"] == "12-24/01-03", visit
    walk.accept_refresh((visit,))
    out.mkdir(parents=True, exist_ok=False)

    class LocalHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 940}, locale="en-US")
                requests, errors = [], []
                page.on("request", lambda r: requests.append(r.post_data_json) if r.url.endswith("/walk/plan") else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                options = page.request.get(f"http://127.0.0.1:{server.server_port}/walk/map").json()
                center_x, center_y = options["jfk_view_center"]
                canvas = page.locator("#campus")
                card = page.locator("#sidewalk-permit-alert")
                plan_response = "**/walk/plan"

                def click_on_map(node):
                    page.locator("#jfk-map").click()
                    for _ in range(3):
                        page.locator("#zoom-out").click()
                    box = canvas.bounding_box()
                    factor = min(box["width"]/438, box["height"]/375) * .55
                    x, y = walk.nav.graph.positions[node]
                    canvas.click(position={"x": box["width"]/2+(x-center_x)*factor,
                                           "y": box["height"]/2-(y-center_y)*factor})

                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                click_on_map(NEAR_ORIGIN)
                with page.expect_response(plan_response) as first:
                    page.locator("#navigate").click()
                initial = first.value.json()
                assert initial["status"] == "ROUTE" and card.is_hidden(), initial
                revision = initial["source_status"]["revision"]
                before = len(requests)
                clock = perf_counter()
                real = walk.refresh_sidewalk_permits()
                assert real["status"] == "FETCHED" and any(q["id"] == EXPECTED_PERMIT for q in real["permits"]), real
                card.get_by_text("48 Jfk St").wait_for(timeout=10000)
                delay = perf_counter() - clock
                initial_request = first.value.request.post_data_json
                seated = walk.plan(initial_request)
                assert seated["source_status"]["revision"] == revision
                assert [tuple(point) for point in seated["route"]] == [tuple(point) for point in initial["route"]]
                assert len(requests) == before, requests
                page.screenshot(path=out / "official_permit_during_walk.png", full_page=True)

                with patch.object(live, "fetch_permits", return_value={"status": "UNAVAILABLE", "checked_at": datetime.now(NY)}):
                    walk.refresh_sidewalk_permits()
                card.wait_for(state="hidden", timeout=10000)
                assert len(requests) == before

                observation = walk.refresh_sidewalk_permits()
                assert observation["status"] == "FETCHED"
                card.get_by_text("48 Jfk St").wait_for(timeout=10000)
                assert len(requests) == before
                with page.expect_response(plan_response) as moved:
                    click_on_map(OTHER_SIDE)
                moved_route = moved.value.json()
                assert moved_route["status"] == "ROUTE", moved_route
                card.wait_for(state="hidden")
                assert len(requests) == before + 1 and not errors, (requests, errors)
                browser.close()
        finally:
            server.shutdown()

    receipt = {"visit_sha256": visit["hash"], "permit_hash": real["sha256"], "permit_checked_at": real["checked_at"].isoformat(),
            "usable_permit_rows": real["permits"], "fetch_and_browser_seconds": delay,
            "initial_route": initial, "same_route_with_permit": seated, "other_side_route": moved_route,
            "extra_browser_plans_during_source_changes": 0,
            "controlled_outage_card_removed": True, "browser_errors": errors,
            "physical_closure_observed": False, "permit_row_change_observed": False}
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2, allow_nan=False), encoding="utf-8")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium", required=True)
    result = verify(parser.parse_args())
    print("Verified live permit address warning and unchanged route", result["initial_route"]["distance_m"])
