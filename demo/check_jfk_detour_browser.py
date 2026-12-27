"""Exercise same-origin detouring with the live permit and a user preference."""
import argparse
import json
from datetime import datetime
from pathlib import Path
from threading import Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright


START = 7628856055


def verify(args):
    campus, crosswalks, jfk, yard, detour, output = (getattr(args, k).resolve() for k in
                                                   ("campus", "crosswalks", "jfk", "yard", "detour", "output"))
    from start import Handler, ThreadingHTTPServer
    import harvard_live as live
    from harvard_eliot_house import PERMIT_ID as ELIOT_PERMIT_ID, WALKWAY as ELIOT_WALKWAY
    from harvard_jfk_detour import PERMIT_ID, WALKWAY
    from harvard_notices import NY
    from harvard_public_yard import VISITOR_SOURCE_ID

    walk = live.LiveNavigation(campus_sources=campus, crosswalk_network=crosswalks, jfk_network=jfk,
                               yard_connector=yard, jfk_detour=detour, jfk_eliot_crossing=args.eliot_crossing)
    selected = ELIOT_WALKWAY if args.eliot_crossing else WALKWAY
    selected_permit = ELIOT_PERMIT_ID if args.eliot_crossing else PERMIT_ID
    selected_arcs = set(walk.walkway_choices[selected]["native_arc_ids"])
    visit = live.check_source(next(s for s in walk.sources if s["id"] == VISITOR_SOURCE_ID))
    assert visit["status"] == "FETCHED" and visit["visit_public_window"] == "12-24/01-03", visit
    walk.accept_refresh((visit,))
    output.mkdir(parents=True, exist_ok=False)

    class LocalHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 940}, locale="en-US")
                requests, errors = [], []
                page.on("request", lambda request: requests.append(request.post_data_json) if request.url.endswith("/walk/plan") else None)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url + "/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                page.locator("#jfk-map").click()
                for _ in range(3):
                    page.locator("#zoom-out").click()
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                center_x, center_y = page.request.get(url+"/walk/map").json()["jfk_view_center"]
                factor = min(box["width"]/438, box["height"]/375) * .55
                x, y = walk.nav.graph.positions[START]
                if args.eliot_crossing:
                    east = walk.nav.graph.positions[7629147475]
                    signal = walk.nav.graph.positions[11728621869]
                    x, y = (a + .21 * (b-a) for a, b in zip(east, signal, strict=True))
                canvas.click(position={"x": box["width"]/2 + (x-center_x)*factor,
                                       "y": box["height"]/2 - (y-center_y)*factor})
                with page.expect_response("**/walk/plan") as r:
                    page.locator("#navigate").click()
                normal = r.value.json()
                assert normal["status"] == "ROUTE" and set(normal["native_arc_ids"]) & selected_arcs, normal
                assert not page.locator("#walkway-option").is_visible()
                observed = None
                for _ in range(2):
                    observed = walk.refresh_sidewalk_permits()
                    if observed["status"] == "FETCHED":
                        break
                assert observed["status"] == "FETCHED" and any(p["id"] == selected_permit for p in observed["permits"]), observed
                button = page.locator("#toggle-walkway")
                button.wait_for(state="visible", timeout=12000)
                if args.eliot_crossing:
                    page.locator("#sidewalk-permit-addresses").get_by_text("Harvard’s separate Memorial Drive detour notice").wait_for()
                    pick = page.locator("#walkway-scope")
                    if pick.is_visible():
                        pick.select_option(selected)
                assert len(requests) == 1
                page.screenshot(path=output/"ordinary_route.png", full_page=True)
                started = perf_counter()
                with page.expect_response("**/walk/plan") as r:
                    button.click()
                asked = r.value.request.post_data_json
                avoidance = r.value.json()
                assert asked["avoid_walkway"] == selected and avoidance["status"] == "ROUTE", avoidance
                assert avoidance["gate_names"] == normal["gate_names"]
                assert avoidance["walkway_avoidance"]["id"] == selected
                assert not set(avoidance["native_arc_ids"]) & selected_arcs
                assert avoidance["distance_m"] > normal["distance_m"]
                page.locator("#route-summary").get_by_text("Route updated", exact=False).wait_for()
                browser_update_ms = (perf_counter() - started) * 1000
                page.screenshot(path=output/"chosen_detour.png", full_page=True)

                with patch.object(live, "fetch_permits", return_value={"status": "UNAVAILABLE", "checked_at": datetime.now(NY)}):
                    walk.refresh_sidewalk_permits()
                page.wait_for_function("() => document.querySelector('#sources').textContent.includes('Cambridge sidewalk permits · unavailable')")
                assert button.is_visible() and button.inner_text() == "Stop avoiding this sidewalk" and len(requests) == 2
                held = walk.plan(asked)
                assert held["route"] == [tuple(p) for p in avoidance["route"]]
                with page.expect_response("**/walk/plan") as r:
                    button.click()
                restored = r.value.json()
                assert r.value.request.post_data_json["avoid_walkway"] is None and restored["route"] == normal["route"]
                assert normal["source_status"]["revision"] == restored["source_status"]["revision"]
                refusal = None
                if args.eliot_crossing:
                    unsafe = walk.nav.graph.positions[7628877404]
                    response = page.request.post(url + "/walk/plan", data={**asked, "x": unsafe[0], "y": unsafe[1]})
                    assert response.ok
                    refusal = response.json()
                    assert refusal["status"] == "UNKNOWN_START", refusal
                assert not errors and len(requests) == 3, (requests, errors)
                browser.close()
        finally:
            server.shutdown()

    report = {"normal": normal, "user_detour": avoidance, "after_clear": restored, "permit_sha256": observed["sha256"],
              "visit_sha256": visit["hash"], "permit_observed_at": observed["checked_at"].isoformat(),
              "automatic_replans_from_permit": 0, "controlled_permit_fetch_failure": True,
              "click_to_updated_route_summary_ms": browser_update_ms,
              "site_observed_closed": False, "browser_errors": errors, "requests": requests,
              "permit_scope": selected, "no_safe_attachment_result": refusal}
    (output/"receipt.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(normal["distance_m"], avoidance["distance_m"], restored["distance_m"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("campus", "crosswalks", "jfk", "yard", "detour", "output"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--eliot-crossing", type=Path, help="Exercise Eliot House permit with the permanent JFK crossing")
    verify(parser.parse_args())
