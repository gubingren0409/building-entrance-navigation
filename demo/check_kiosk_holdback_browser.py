"""Observe automatic browser recovery while a single real publisher result is held."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from check_winter_entry_browser import STREET_NODE, is_plan
from start import Handler, ThreadingHTTPServer
import harvard_live as live
from harvard_kiosk_holdback_trial import signature
from harvard_public_yard import VISITOR_SOURCE_ID


def verify(args):
    with TemporaryDirectory(prefix="harvard-kiosk-browser-") as temp:
        walk = live.LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                                   jfk_network=args.jfk, yard_connector=args.yard,
                                   notice_state_path=Path(temp) / "notices.sqlite3", early_kiosk_route=True)

        class LocalHandler(Handler):
            def walking(self):
                return walk

            def log_message(self, *args):
                pass

        official = {spec["id"]: live.check_source(spec) for spec in walk.sources
                    if spec["id"] in {VISITOR_SOURCE_ID, live.KIOSK_SOURCE_ID}}
        visitor = official[VISITOR_SOURCE_ID]
        kiosk = official[live.KIOSK_SOURCE_ID]
        if visitor.get("visit_public_window") != "12-24/01-03" or kiosk["status"] != "FETCHED":
            raise ValueError("The required official responses could not be read: "
                             f"Visit {visitor['status']}, Kiosk {kiosk['status']}: {kiosk.get('error', '')}")
        allow_kiosk, held = Event(), Event()
        failures = []

        def retrieve(spec):
            key = spec["id"]
            if key == live.KIOSK_SOURCE_ID:
                held.set()
                if not allow_kiosk.wait(30):
                    raise TimeoutError("Controlled Kiosk hold did not end")
            if key in official:
                return official[key]
            return {**spec, "checked_at": visitor["checked_at"], "claims": [], "status": "UNAVAILABLE" if key == "D01"
                    else "FETCHED", "calendar": None}

        def discover(spec):
            return {"id": spec[0], "url": spec[1], "checked_at": visitor["checked_at"],
                    "status": "FETCHED", "claims": []}, []

        def refresh():
            try:
                walk.refresh()
            except Exception as error:
                failures.append(str(error))

        with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server, \
                patch.object(live, "check_source", retrieve), patch.object(live, "discover", discover):
            Thread(target=server.serve_forever, daemon=True).start()
            worker = Thread(target=refresh, daemon=True)
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=args.chromium)
                    page = browser.new_page(viewport={"width": 1410, "height": 900}, locale="en-US")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                    page.locator("#source-box summary").click()
                    page.select_option("#identity", "visitor")
                    canvas = page.locator("#campus")
                    x, y = walk.nav.graph.positions[STREET_NODE]
                    box = canvas.bounding_box()
                    scale = min(box["width"] / 438, box["height"] / 375)
                    canvas.click(position={"x": box["width"] / 2 + (x - 325720) * scale,
                                           "y": box["height"] / 2 - (y - 4693440) * scale})
                    with page.expect_response(is_plan) as first:
                        page.get_by_role("button", name="Find an alternative to Dexter Gate").click()
                    initial = first.value.json()
                    assert initial["status"] == "NOTICE_REFRESH_PENDING", initial
                    with page.expect_response(is_plan, timeout=12000) as automatic:
                        begin = perf_counter()
                        worker.start()
                        assert held.wait(4)
                    scoped = automatic.value.json()
                    early_delay = perf_counter() - begin
                    assert scoped["status"] == "ROUTE" and not allow_kiosk.is_set() and worker.is_alive(), scoped
                    assert scoped["source_status"]["route_checked_while_pending"] == live.KIOSK_SOURCE_ID
                    assert scoped["gate_names"] == ["Morgan Gate"], scoped
                    page.get_by_text("Route checked while the Brattle crosswalk notice is still loading.").wait_for()
                    page.screenshot(path=args.output / "before_kiosk_release.png", full_page=True)
                    with page.expect_response(is_plan, timeout=12000) as completed:
                        allow_kiosk.set()
                    final = completed.value.json()
                    assert signature(final) == signature(scoped), final
                    assert not final["source_status"].get("route_checked_while_pending") and not errors, errors
                    browser.close()
            finally:
                allow_kiosk.set()
                server.shutdown()
                if worker.ident is not None:
                    worker.join(5)
                if not worker.is_alive():
                    walk.notice_state.close()
        assert not failures, failures
        return {"before_refresh": initial, "during_controlled_hold": scoped, "after_release": final,
                "browser_retry_seconds": early_delay, "actual_publisher_change_observed": False,
                "real_direct_rows": {key: {"status": row["status"], "url": row["url"], "sha256": row["hash"],
                                           "observed_at": row["checked_at"].isoformat()}
                                     for key, row in official.items()},
                "other_sources": "controlled transport with no new notice; unavailable calendar",
                "browser_errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    result = verify(args)
    (args.output / "receipt.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print("Browser pending → scoped Morgan route → matching settled route", result["browser_retry_seconds"])
