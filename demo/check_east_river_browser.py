"""Compare base and optional river maps against the same official source reads."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
import json
from math import dist
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(args):
    evidence, output = args.evidence.resolve(), args.output.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_east_river import START
    from harvard_eliot_house import WALKWAY
    from harvard_graph import PROJECT
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notices import NY

    output.mkdir(parents=True, exist_ok=False)
    old = current_navigation(evidence)
    walk = current_navigation(evidence, east_river=evidence / "stage55_east_river/reviewed_east_river.json")
    with ThreadPoolExecutor(max_workers=3) as workers:
        requests = [workers.submit(func) for func in
                    (walk.refresh, walk.refresh_sidewalk_permits, walk.refresh_house_advisory)]
        for request in requests:
            request.result()

    clock = datetime.now(NY)
    captured = walk.read_sources()
    old.rows, old.last_good, old.verified_releases = captured.rows, captured.saved, captured.releases
    old.sidewalk_permits, old.house_advisory = captured.permits, captured.house_advisory
    state, public = walk.snapshot(clock)
    graph = walk.nav.graph

    def request(point, **extra):
        return {"x": point[0], "y": point[1], "building": "yard_entry", "identity": "visitor", **extra}

    def brief(row):
        return {key: row.get(key) for key in ("status", "distance_m", "door", "gate_names", "route",
                                             "native_arc_ids", "reason", "jfk_approach")}

    in_scope = [START, 7841481421, 8766414568]
    baseline_pairs = []
    for node in sorted(old.nav.graph.vertices)[::10]:
        payload = request(old.nav.graph.positions[node])
        before, after = (brief(run.plan(payload, now=clock)) for run in (old, walk))
        assert before == after, node
        baseline_pairs.append({"node": node, "request": payload, "before": before, "after": after})

    paired = []
    for node in in_scope:
        point = graph.positions[node]
        for flags in ({}, {"avoid_walkway": WALKWAY}, {"step_free": True}):
            payload = request(point, **flags)
            before, after = (brief(run.plan(payload, now=clock)) for run in (old, walk))
            assert before["status"] == "UNKNOWN_START", before
            if flags.get("step_free"):
                assert after["status"] != "ROUTE", after
            else:
                assert after["status"] == "ROUTE" and after["jfk_approach"]["east_river"], after
                assert abs(sum(dist(a, b) for a, b in zip(after["route"], after["route"][1:]))
                           - after["distance_m"]) < .01, after
            paired.append({"node": node, "request": payload, "before": before, "after": after})

    off_path = {}
    for name, lonlat in {
        "west_end_beyond_reviewed_trace": (-71.1224344, 42.3696703),
        "bridge_approach_on_other_bank": (-71.1228349, 42.3692470),
        "unclear_temporary_crossing": (-71.1212989, 42.369747),
    }.items():
        payload = request(PROJECT.transform(*lonlat))
        result = brief(walk.plan(payload, now=clock))
        assert result["status"] == "UNKNOWN_START", (name, result)
        off_path[name] = {"request": payload, "outcome": result}

    blocked = graph.by_way[354210195].intersection(graph.east_river_arcs)
    assert blocked and state.closed_arcs.isdisjoint(blocked)
    controlled = replace(state, closed_arcs=state.closed_arcs.union(blocked))
    cut = walk.plan_with_state(request(graph.positions[START]), controlled, public, clock, True, sources=captured)
    assert cut["status"] != "ROUTE", cut

    # A separate controlled calendar confirms last-metre navigation to a real door.
    library = current_navigation(evidence, east_river=evidence / "stage55_east_river/reviewed_east_river.json")
    library.rows, library.last_good = captured.rows, captured.saved
    _, library_status = library.snapshot(clock)
    calendar_at = clock - timedelta(minutes=1)
    library.accept_refresh(({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
                             "checked_at": clock, "claims": [], "calendar": (
                                 clock.date(), {"widener": [(calendar_at, clock + timedelta(hours=2))]})},))
    library_query = request(graph.positions[START], building="widener", identity="harvard_id")
    late = brief(library.plan(library_query, now=clock))
    assert late["status"] == "ROUTE" and late["door"].get("photo_url"), late

    class TestHandler(Handler):
        def walking(self):
            return self.server.scenario_navigation

        def log_message(self, *args):
            pass

    errors = []
    with ThreadingHTTPServer(("127.0.0.1", 0), TestHandler) as service:
        service.scenario_navigation = walk
        worker = Thread(target=service.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as client:
                headless = client.chromium.launch(executable_path=args.chromium)
                page = headless.new_page(viewport={"width": 1450, "height": 950}, locale="en-US")
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{service.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                page.locator("#eliot-house-advisory summary").click()
                page.get_by_role("button", name="Choose a river-side start").click()
                page.locator("#campus").press("Enter")
                is_plan = lambda response: urlsplit(response.url).path == "/walk/plan"
                with page.expect_response(is_plan) as planned:
                    page.get_by_role("button", name="Start walking directions").click()
                routed = planned.value.json()
                assert routed["status"] == "ROUTE" and routed["jfk_approach"]["east_river"], brief(routed)
                page.get_by_text("Eastern river approach on mapped sidewalks", exact=False).wait_for()
                page.screenshot(path=output / "mapped_river_to_yard.png", animations="disabled")
                with page.expect_response(is_plan) as accessible:
                    page.locator("#step-free").check()
                refused = accessible.value.json()
                assert refused["status"] != "ROUTE" and "Step-free" in refused["reason"], refused
                page.get_by_text("Step-free access on the eastern river approach", exact=False).wait_for()

                page.close()
                service.scenario_navigation = library
                door_page = headless.new_page(viewport={"width": 1450, "height": 950}, locale="en-US")
                door_page.on("pageerror", lambda error: errors.append(str(error)))
                door_page.goto(f"http://127.0.0.1:{service.server_port}/walk", wait_until="domcontentloaded")
                door_page.select_option("#destination", "widener")
                door_page.select_option("#identity", "harvard_id")
                door_page.locator("#eliot-house-advisory summary").click()
                door_page.get_by_role("button", name="Choose a river-side start").click()
                door_page.locator("#campus").press("Enter")
                with door_page.expect_response(is_plan) as covered:
                    door_page.get_by_role("button", name="Start walking directions").click()
                door_route = covered.value.json()
                assert door_route["status"] == "ROUTE" and door_route["door"].get("photo_url"), brief(door_route)
                door_page.locator("#arrival img").wait_for()
                door_page.wait_for_function("document.querySelector('#arrival img')?.naturalWidth > 0")
                door_page.locator("#arrival").screenshot(path=output / "controlled_widener_door.png",
                                                        animations="disabled")
                assert not errors, errors
                headless.close()
        finally:
            service.shutdown()
            worker.join(timeout=5)

    receipt = {"checked_at": clock.isoformat(), "actual_yard_access": public["yard_access"],
               "actual_library_schedule": library_status["schedule"], "actual_sources": public["sources"],
               "official_river_advisory": public["eliot_house_advisory"],
               "base_arc_count": len(old.nav.graph.arcs), "preview_arc_count": len(graph.arcs),
               "paired_original_starts": baseline_pairs, "paired_river_starts": paired,
               "off_path_controls": off_path,
               "controlled_crossing_cut": {"crossing": 354210195, "arcs": sorted(blocked),
                                           "outcome": brief(cut)},
               "controlled_library_open": {"request": library_query, "outcome": late},
               "browser_actual_schedule": {"normal": brief(routed), "step_free": brief(refused), "errors": errors},
               "browser_controlled_library_open": {"outcome": brief(door_route), "door_photo_loaded": True}}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf8")
    print("Base versus river graph, actual Yard plan, controlled crossing cut, and covered door checked.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", required=True)
    run(parser.parse_args())
