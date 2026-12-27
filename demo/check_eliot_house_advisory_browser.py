"""Exercise Harvard's live guidance and controlled source faults in the walking UI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from shapely.geometry import LineString

def run(args):
    evidence = args.evidence.resolve()
    output = args.output.resolve()
    frozen_publisher = args.frozen_publisher.resolve()
    from start import Handler, LiveNavigation, ThreadingHTTPServer
    from harvard_eliot_house import WALKWAY
    from harvard_eliot_house_advisory import URL, read_advisory
    from harvard_notices import NY

    output.mkdir(parents=True, exist_ok=False)
    walking = LiveNavigation(
        crosswalk_network=evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        campus_sources=evidence / "official_access_extended",
        jfk_network=evidence / "jfk_connector/reviewed_jfk_final.json",
        yard_connector=evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        jfk_detour=evidence / "jfk_permit_detour/reviewed_detour_links.json",
        jfk_eliot_crossing=evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
    )
    now = datetime.now(NY)
    start, end = now - timedelta(minutes=1), now + timedelta(hours=1)
    policy = replace(walking.yard_policy, start=start, end=end, public_from=start.date(),
                     public_through=end.date(), observed=start.date())
    walking.yard_review.load = lambda: policy
    walking.accept_refresh(({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/",
                             "status": "FETCHED", "checked_at": now, "claims": [],
                             "calendar": (now.date(), {"widener": [(start, end)]})},))
    walking.refresh_sidewalk_permits()
    graph = walking.nav.graph
    candidate = set(walking.walkway_choices[WALKWAY]["native_arc_ids"])

    def request(node, **kwargs):
        x, y = graph.positions[node]
        return {"x": x, "y": y, "building": "yard_entry", "identity": "visitor", **kwargs}

    queries = {
        "east": request(7629147475), "east_avoid": request(7629147475, avoid_walkway=WALKWAY),
        "west": request(7628615194), "memorial_avoid": request(7628877404, avoid_walkway=WALKWAY),
        "east_avoid_no_steps": request(7629147475, avoid_walkway=WALKWAY, step_free=True),
    }
    rows = {}

    def inspect_state(label, at):
        state, status, *_ = walking.snapshot(at)
        rows[label] = {"revision": status["revision"], "closed_arcs": sorted(state.closed_arcs),
                       "advisory": status["eliot_house_advisory"], "routes": {}}
        for key, query in queries.items():
            result = walking.plan(query, now=at)
            rows[label]["routes"][key] = {field: result.get(field) for field in
                                          ("status", "route", "distance_m", "door", "native_arc_ids")}

    class HandlerForTrial(Handler):
        def walking(self):
            return walking

        def log_message(self, *args):
            pass

    attempts, errors, panels = [], [], {}
    coverage = None
    archived_bytes = frozen_publisher.read_bytes()
    with ThreadingHTTPServer(("127.0.0.1", 0), HandlerForTrial) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as client, ThreadPoolExecutor(max_workers=1) as source_worker:
                browser = client.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1410, "height": 940}, locale="en-US")
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda req: attempts.append(req.post_data_json)
                        if urlsplit(req.url).path == "/walk/plan" else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                panel = page.locator("#eliot-house-advisory")
                page.locator("#eliot-house-advisory[data-status=CHECKING]").wait_for()
                panel.locator("summary").click()
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                canvas = page.locator("#campus")
                bounds = canvas.bounding_box()
                x, y = graph.positions[7628615011]
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                canvas.click(position={"x": bounds["width"]/2 + (x-325720)*scale,
                                       "y": bounds["height"]/2 - (y-4693440)*scale})
                with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan") as planned:
                    page.get_by_role("button", name="Start walking directions").click()
                before = planned.value.json()
                assert before["status"] == "ROUTE", before
                request_count = len(attempts)
                inspect_state("checking", datetime.now(NY))
                started = perf_counter()
                live = source_worker.submit(walking.refresh_house_advisory).result()
                fetch_seconds = perf_counter() - started
                assert live["status"] == "PUBLISHER_GUIDANCE", live

                def observe(label, expected):
                    page.locator(f"#eliot-house-advisory[data-status={expected}]").wait_for(timeout=20000)
                    inspect_state(label, datetime.now(NY))
                    panels[label] = panel.inner_text()
                    assert panel.locator("#eliot-house-source").get_attribute("href") == URL
                    assert len(attempts) == request_count

                observe("live", "PUBLISHER_GUIDANCE")
                assert "north sidewalk of Memorial Drive" in panels["live"]
                assert "river-side sidewalk" in panels["live"]
                assert "2027" not in panels["live"] and "JFK" not in panels["live"]
                panel.screenshot(path=output / "memorial_drive_guidance.png", animations="disabled")
                with walking.lock:
                    walking.house_advisory = {**live, "checked_at": now -
                                              timedelta(seconds=walking.poll_seconds * 2 + 40)}
                observe("stale", "STALE")
                revised = archived_bytes.replace(b"will be restricted and re-routed",
                                                 b"has reopened; it will no longer be diverted", 1)
                assert revised != archived_bytes
                with walking.lock:
                    walking.house_advisory = read_advisory(revised, datetime.now(NY))
                observe("changed", "REVIEW_REQUIRED")
                with walking.lock:
                    walking.house_advisory = {"status": "UNAVAILABLE", "checked_at": datetime.now(NY)}
                observe("unavailable", "UNAVAILABLE")
                recovery = source_worker.submit(walking.refresh_house_advisory).result()
                assert recovery["status"] == "PUBLISHER_GUIDANCE", recovery
                observe("recovered", "PUBLISHER_GUIDANCE")
                after = json.loads(json.dumps(walking.plan(attempts[0])))
                for field in ("status", "route", "distance_m", "door", "native_arc_ids"):
                    assert after.get(field) == before.get(field), field
                advisory_plan_requests = len(attempts)
                if args.verify_river_origin:
                    page.get_by_role("button", name="Show river-side routing coverage").click()
                    with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan") as refused:
                        canvas.press("Enter")
                    river = refused.value.json()
                    assert river["status"] == "UNKNOWN_START" and not river.get("route"), river
                    assert river["coverage_notice"] == {"scope": "memorial_river_approach", "source": URL}
                    page.get_by_text("River-side connection unverified", exact=True).wait_for()
                    assert page.get_by_role("link", name="Harvard construction notice").get_attribute("href") == URL
                    assert page.locator("#river-coverage-key").is_visible()
                    page.screenshot(path=output / "river_origin_refusal.png", animations="disabled")
                    coverage = {"request": attempts[-1], "status": river["status"], "reason": river["reason"],
                                "provenance": river["coverage_notice"], "door": river.get("door"),
                                "route": river.get("route"), "plan_request_count": len(attempts)}
                    page.get_by_role("button", name="Reset map view").click()
                    bounds = canvas.bounding_box()
                    scale = min(bounds["width"] / 438, bounds["height"] / 375)
                    with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan") as returned:
                        canvas.click(position={"x": bounds["width"]/2 + (x-325720)*scale,
                                               "y": bounds["height"]/2 - (y-4693440)*scale})
                    restored = returned.value.json()
                    for field in ("status", "door"):
                        assert restored.get(field) == before.get(field), field
                    distance_drift = abs(restored["distance_m"] - before["distance_m"])
                    shape_drift = LineString(restored["route"]).hausdorff_distance(LineString(before["route"]))
                    assert distance_drift <= .02 and shape_drift <= .02, (distance_drift, shape_drift)
                    coverage["known_origin_recovery"] = {field: restored[field] for field in
                                                         ("status", "distance_m", "door")}
                    coverage["known_origin_recovery"].update(distance_drift_m=distance_drift,
                                                              shape_drift_m=shape_drift)
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
    initial = rows["checking"]
    for row in rows.values():
        for field in ("revision", "closed_arcs", "routes"):
            assert row[field] == initial[field], field
    assert candidate.isdisjoint(initial["closed_arcs"])
    assert initial["routes"]["east"]["status"] == "ROUTE"
    avoided = initial["routes"]["east_avoid"]
    assert avoided["status"] == "ROUTE" and candidate.isdisjoint(avoided["native_arc_ids"])
    assert initial["routes"]["memorial_avoid"]["status"] != "ROUTE"
    assert initial["routes"]["east_avoid_no_steps"]["status"] != "ROUTE"
    receipt = {"study_clock": now.isoformat(), "controlled_yard_and_library_schedule": True,
               "controlled_source_cases": ["stale", "changed", "unavailable"],
               "actual_publisher_reads": ["live", "recovered"], "first_fetch_seconds": fetch_seconds,
               "frozen_publisher_sha256": sha256(archived_bytes).hexdigest(),
               "route_request_count_before": request_count, "route_request_count_after": advisory_plan_requests,
               "river_origin_check": coverage,
               "active_route": {field: before.get(field) for field in ("status", "distance_m", "door", "route")},
               "browser_errors": errors, "rows": rows, "panel_text": panels, "requests": queries}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf8")
    print("Six advisory states, five paired requests per state, no additional browser planning requests")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "frozen_publisher", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--verify-river-origin", action="store_true")
    run(parser.parse_args())
