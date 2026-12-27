"""Check a live HKS policy and the charged JFK-to-campus sidewalk connection."""

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from math import dist, fsum
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


ORIGIN = 7628877375
ELIOT_CROSSING = 816847848
CONTROL = "Controlled crosswalk restriction on the JFK waterfront approach"


def run(evidence, hks_campus, certificate, output, chromium, campus=None):
    from start import Handler, ThreadingHTTPServer
    from harvard_hks_access import HKS_POLICY_ID, HKS_POLICY_URL, WEXNER
    from harvard_live import check_source
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notices import NY
    from harvard_reviewed_footway import ReviewedClosure
    from harvard_scoped_footway_masks import ScopedFootwayMask

    output.mkdir(parents=True, exist_ok=False)
    live = current_navigation(evidence, campus=campus, hks_campus=hks_campus, hks_join=certificate,
                              notice_state_path=output / "fixture_notices.sqlite3")
    legacy = current_navigation(evidence, campus=campus, hks_campus=hks_campus)
    source = check_source(dict(id=HKS_POLICY_ID, url=HKS_POLICY_URL, title="HKS building access"))
    assert source["status"] == "FETCHED", source.get("error")
    live.accept_refresh((source,))
    legacy.accept_refresh((source,))
    live.reviewed_replay = True
    graph = live.nav.graph
    assert graph.version == legacy.nav.graph.version and graph.arcs == legacy.nav.graph.arcs
    x, y = graph.positions[ORIGIN]
    q = dict(x=x, y=y, building=WEXNER, identity="harvard_id", step_free=False)
    outside = legacy.plan(q)
    assert outside["status"] == "UNKNOWN_START"
    exact = live.plan(q)
    assert exact["status"] == "ROUTE", (exact["status"], exact.get("reason"))
    assert abs(exact["distance_m"] - fsum(dist(a, b) for a, b in zip(exact["route"], exact["route"][1:]))) < 0.00001

    closing = datetime(2026, 12, 26, 22, 56, tzinfo=NY)
    live.rows = (dict(source, checked_at=closing),)
    longer_after_hours = live.plan(q, now=closing)
    short = dict(q, **dict(zip(("x", "y"), live.hks_approach.points[0], strict=True)))
    assert longer_after_hours["status"] == "GATE_ACCESS_UNCERTAIN"
    assert live.plan(short, now=closing)["status"] == "ROUTE"
    live.rows = (source,)

    fixture = {"provenance": "controlled", "reason": CONTROL, "way": ELIOT_CROSSING}
    fixture_bytes = json.dumps(fixture, indent=2).encode()
    (output / "crossing_control.json").write_bytes(fixture_bytes)
    closed_edges = frozenset(graph.by_way[ELIOT_CROSSING])
    assert closed_edges.intersection(exact["native_arc_ids"])

    class LocalHandler(Handler):
        def walking(self):
            return live

        def do_GET(self):
            if self.path == "/walk/hks-crossing-control":
                return self.send(fixture)
            return super().do_GET()

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url + "/walk", wait_until="domcontentloaded")
                page.locator("#jfk-map").click()
                page.select_option("#destination", WEXNER)
                page.select_option("#identity", "harvard_id")
                page.uncheck("#step-free")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                cx, cy = graph.jfk_view_center
                units = min(box["width"] / 438, box["height"] / 375)
                canvas.click(position={"x": box["width"] / 2 + (x - cx) * units,
                                       "y": box["height"] / 2 - (y - cy) * units})
                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                before = response.value.json()
                assert before["status"] == "ROUTE" and before["door"]["node"] == 1808, before
                assert closed_edges.intersection(before["native_arc_ids"])
                page.get_by_text("Harvard’s winter policy closes Belfer and Taubman", exact=False).wait_for()
                page.screenshot(path=output / "hks_full_route_live.png")

                moment = datetime.now(NY)
                mask = ScopedFootwayMask("controlled:hks-crossing", graph.version, moment,
                                         moment + timedelta(minutes=3), closed_edges)
                event = ReviewedClosure(mask, url + "/walk/hks-crossing-control", "JFK crosswalk control",
                                        CONTROL, moment, moment, "controlled", sha256(fixture_bytes).hexdigest(),
                                        "Controlled crossing mask. The HKS winter policy remains the real publisher response.")
                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    live.reviewed_footway = (event,)
                during = response.value.json()
                assert during["status"] == "ROUTE" and during["door"]["node"] == 1808
                assert closed_edges.isdisjoint(during["native_arc_ids"])
                assert during["distance_m"] > before["distance_m"]
                page.get_by_text(CONTROL, exact=False).first.wait_for()
                page.locator("#fit").click()
                page.screenshot(path=output / "hks_crossing_control_detour.png")

                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    live.reviewed_footway = ()
                after = response.value.json()
                assert after["status"] == "ROUTE" and before["route"] == after["route"]
                assert before["native_arc_ids"] == after["native_arc_ids"]
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    report = {"source": {key: source[key] for key in ("url", "hash", "status")},
              "checked_at": source["checked_at"].isoformat(), "connector_certificate_sha256": sha256(certificate.read_bytes()).hexdigest(),
              "no_join_control": outside["status"], "same_native_graph": True, "exact_start": exact,
              "full_route_actual_policy": before, "controlled_crossing_detour": during,
              "controlled_crossing_restored": after, "blocked_native_arc_ids": sorted(closed_edges),
              "controlled_longer_arrival_denied": longer_after_hours["status"]}
    (output / "receipt.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("HKS linked route:", before["distance_m"], "controlled detour:", during["distance_m"],
          "restored:", after["distance_m"], "target:", after["door"]["node"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "hks-campus", "certificate", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--campus", type=Path)
    parser.add_argument("--chromium", required=True)
    options = parser.parse_args()
    run(options.evidence.resolve(), options.hks_campus.resolve(), options.certificate.resolve(),
        options.output.resolve(), options.chromium, options.campus.resolve() if options.campus else None)
