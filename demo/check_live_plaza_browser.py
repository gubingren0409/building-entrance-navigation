"""Verify current Cambridge plaza work context alongside a real visitor route."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from shapely.geometry import LineString


def run(evidence, output, chromium, source_capture):
    evidence, output = evidence.resolve(), output.resolve()
    source_capture = source_capture.resolve() if source_capture else None
    from start import Handler, ThreadingHTTPServer
    from harvard_live import KIOSK_SOURCE_ID, LiveNavigation, check_source
    from harvard_navigation import encode_claim
    from harvard_notice_state import decode_claim, instant
    from harvard_notices import NY

    campus = evidence / "official_access_extended"
    connector = evidence / "yard_connection_independent/verified_walking_connector_internal.json"
    if not (campus / "widener_pathways.json").is_file():
        campus = Path(__file__).resolve().parents[1] / "campus-geometry"
        connector = campus / "verified_walking_connector_internal.json"
    options = {"campus_sources": campus, "yard_connector": connector,
               "crosswalk_network": evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
               "jfk_network": evidence / "jfk_connector/reviewed_jfk_final.json",
               "jfk_detour": evidence / "jfk_permit_detour/reviewed_detour_links.json",
               "jfk_eliot_crossing": evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
               "east_river": evidence / "stage55_east_river/reviewed_east_river.json"}
    app = LiveNavigation(**options)
    assert app.plaza_fence is not None
    if source_capture:
        capture = json.loads(source_capture.read_text(encoding="utf-8"))
        rows = capture["rows"]
        captured_at = instant(capture["captured_at"])

        def decode_hours(venues):
            return {key: [tuple(instant(t) for t in period) for period in periods] for key, periods in venues.items()}

        for row in rows:
            row["checked_at"] = instant(row["checked_at"])
            row["claims"] = [decode_claim(c, row["url"]) for c in row["claims"]]
            if row["id"] == "D01":
                today, hours = row["calendar"]
                row["calendar"] = date.fromisoformat(today), decode_hours(hours)
                row["calendar_days"] = {date.fromisoformat(d): decode_hours(h) for d, h in row["calendar_days"].items()}
    else:
        source_ids = {KIOSK_SOURCE_ID, "D01", "E05", "E06", "V01"}
        with ThreadPoolExecutor(max_workers=5) as pool:
            rows = tuple(pool.map(check_source, (s for s in app.sources if s["id"] in source_ids)))
        captured_at = datetime.now(NY)
    assert len(rows) == 5 and all(row["status"] == "FETCHED" for row in rows), rows
    kiosk = next(row for row in rows if row["id"] == KIOSK_SOURCE_ID)
    assert kiosk.get("plaza_work_week"), kiosk["id"]
    other_sources = tuple(row for row in rows if row["id"] != KIOSK_SOURCE_ID)
    graph = app.nav.graph
    origin = graph.positions[7629147387]
    inner = app.plaza_fence.representative_point().coords[0]
    bound = tuple(graph.positions[n] for n in (7628615012, 12313132514, 7628615009))
    assert not graph.intersecting_arcs(app.plaza_fence)

    def query(point):
        return {"x": point[0], "y": point[1], "building": "yard_entry", "identity": "visitor", "step_free": False}

    def responses():
        return [app.plan(query(point), now=captured_at) for point in (origin, inner, *bound)]

    def core(row):
        keys = ("status", "gate_names", "door", "route", "distance_m", "native_arc_ids", "gate_legs", "arc_ids",
                "revalidate_at", "start", "click_gap_m")
        return {key: row[key] for key in keys if key in row}

    app.accept_refresh(other_sources)
    before = responses()
    app.accept_refresh(rows)
    after = responses()
    matched = [{"start": point, "before": core(first), "after": core(second)}
               for point, first, second in zip((origin, inner, *bound), before, after, strict=True)]
    assert all(pair["before"] == pair["after"] for pair in matched), matched
    assert after[0]["status"] == "ROUTE" and after[0]["gate_names"] == ["Wadsworth Gate"], after[0]
    assert after[1]["status"] == "UNKNOWN_START" and "route" not in after[1], after[1]
    assert after[1]["plaza_context"] == "UNROUTABLE_MAPPED_WORKSITE_START"
    assert all(app.plaza_fence.distance(LineString(row["route"])) > 0 for row in after if len(row.get("route", ())) > 1)
    state, view = app.snapshot(captured_at)
    assert not state.closed_arcs and view["plaza_construction"]["state"] == "WORK_LISTED"
    assert not {"crosswalks:crosswalk"} & {ev["key"] for ev in view["events"] + view["upcoming"]}

    # Start a new session so the nearby walk is already active when the official row is delivered.
    session = LiveNavigation(**options)
    session.accept_refresh(other_sources)
    if source_capture:
        snapshot, plan = session.snapshot, session.plan
        session.snapshot = lambda: snapshot(captured_at)
        session.plan = lambda data: plan(data, now=captured_at)

    class TrialHandler(Handler):
        def walking(self):
            return session

        def log_message(self, *_):
            pass

    output.mkdir(parents=True, exist_ok=False)
    frozen_rows = [{**row, "claims": [encode_claim(c) for c in row["claims"]]} for row in rows]
    for row in frozen_rows:
        if "calendar_days" in row:
            row["calendar_days"] = {d.isoformat(): h for d, h in row["calendar_days"].items()}
    (output / "official_capture.json").write_text(json.dumps(
        {"captured_at": captured_at.isoformat(), "rows": frozen_rows}, indent=2, ensure_ascii=False,
        default=lambda value: value.isoformat()) + "\n", encoding="utf-8")

    with ThreadingHTTPServer(("127.0.0.1", 0), TrialHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors, plans = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: plans.append(request.url)
                        if urlsplit(request.url).path == "/walk/plan" else None)
                mode = ("ARCHIVED OFFICIAL CAPTURE · fixed clock" if source_capture
                        else "LIVE OFFICIAL READ · controlled delivery order")

                def mark_trial():
                    page.evaluate("""label => {
                        const tag = document.createElement('aside');
                        tag.textContent = label;
                        tag.style.cssText = 'position:fixed;bottom:8px;right:10px;background:#152335;color:white;'
                            + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                        document.body.append(tag);
                    }""", mode)

                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                mark_trial()
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                canvas = page.locator("#campus")

                def locate(point):
                    bounds = canvas.bounding_box()
                    factor = min(bounds["width"] / 438, bounds["height"] / 375)
                    canvas.click(position={"x": bounds["width"] / 2 + (point[0] - 325720) * factor,
                                           "y": bounds["height"] / 2 - (point[1] - 4693440) * factor})

                locate(origin)
                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                first = response.value.json()
                assert first["status"] == "ROUTE" and first["gate_names"] == ["Wadsworth Gate"], first
                assert first["source_status"]["plaza_construction"]["state"] == "MAP_REFERENCE"
                assert first["plaza_context"] == "ROUTE_NEAR_MAPPED_WORKSITE"
                session.accept_refresh(rows)
                page.get_by_text("Published work for the week of", exact=False).wait_for()
                page.get_by_text("This route stays outside the mapped fence", exact=False).wait_for()
                with page.expect_response("**/walk/status") as refreshed:
                    pass
                fresh = refreshed.value.json()
                assert fresh["route_revisions"]["yard_entry"] == first["source_status"]["route_revisions"]["yard_entry"]
                assert len(plans) == 1, plans
                page.locator("#fit").click()
                page.screenshot(path=output / "plaza_live_advisory_and_wadsworth.png")

                page.reload(wait_until="domcontentloaded")
                mark_trial()
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                locate(inner)
                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                rejected = response.value.json()
                assert rejected["status"] == "UNKNOWN_START" and "route" not in rejected
                assert rejected["plaza_context"] == "UNROUTABLE_MAPPED_WORKSITE_START"
                page.locator("#route-summary").get_by_text("pin is inside the mapped Harvard Square Plaza", exact=False).wait_for()
                page.screenshot(path=output / "plaza_unroutable_mapped_start.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    receipt = {"captured_at": captured_at.isoformat(), "publisher_inputs_from_saved_capture": bool(source_capture),
               "delivery_order_controlled": True, "field_verified_fence_alignment": False,
               "map_version": graph.version, "native_directed_arcs": len(graph.arcs), "fence_interior_arcs": [],
               "construction_status": view["plaza_construction"], "matched_route_queries": matched,
               "browser_before": core(first), "browser_inside": core(rejected),
               "browser_route_revision_unchanged": True, "browser_extra_plans_on_notice": 0}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(captured_at.isoformat(), view["plaza_construction"]["week_of"], len(matched), "identical matched route results")
    print("Live advisory route:", first["gate_names"], round(first["distance_m"], 3), "m; worksite pin:", rejected["status"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("evidence", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--chromium", required=True)
    cli.add_argument("--source-capture", type=Path)
    run(**vars(cli.parse_args()))
