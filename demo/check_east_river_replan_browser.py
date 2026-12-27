"""Run the real navigation UI with separately labelled, fixed graph restrictions."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from shapely.geometry import LineString, Point


def brief(plan):
    return {key: plan.get(key) for key in ("status", "reason", "distance_m", "route", "gate_names",
                                           "native_arc_ids", "door", "events", "east_river_restriction")}


def run(args):
    evidence, output, baseline_file = args.evidence.resolve(), args.output.resolve(), args.baseline.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_east_river import SEAM, START
    from harvard_graph import PROJECT
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notice_state import reviewed_watch_id
    from harvard_notices import NY
    from harvard_reviewed_footway import ReviewedClosure
    from harvard_scoped_footway_masks import ScopedFootwayMask

    output.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("stage56_untreated_live", baseline_file)
    untreated = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = untreated
    spec.loader.exec_module(untreated)
    east = evidence / "stage55_east_river/reviewed_east_river.json"
    now = datetime.now(NY)
    walk = current_navigation(evidence, east_river=east)
    walk.refresh()
    permit_fetch = walk.refresh_sidewalk_permits()
    official = walk.read_sources()
    real_clock = datetime.now(NY)
    assert real_clock.date() == now.date()

    baseline = untreated.LiveNavigation(
        crosswalk_network=evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        campus_sources=evidence / "official_access_extended",
        jfk_network=evidence / "jfk_connector/reviewed_jfk_final.json",
        yard_connector=evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        jfk_detour=evidence / "jfk_permit_detour/reviewed_detour_links.json",
        jfk_eliot_crossing=evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        east_river=east,
    )
    for instance in (walk, baseline):
        instance.rows, instance.last_good, instance.verified_releases = official.rows, dict(official.saved), official.releases
        instance.sidewalk_permits = permit_fetch

    graph = walk.nav.graph
    assert graph.version == baseline.nav.graph.version
    crossing = frozenset(graph.by_way[354210195]) & graph.east_river_arcs
    assert len(crossing) == 4
    beginning, ending = real_clock + timedelta(minutes=4), real_clock + timedelta(minutes=8)
    city = "https://www.cambridgema.gov/gis/gisdatadictionary/traffic/traffic_pavementmarkings"
    fixture_hash = sha256(b"Stage 56 controlled Memorial Drive crossing exclusion").hexdigest()
    event = ReviewedClosure(
        ScopedFootwayMask("controlled:memorial-signal", graph.version, beginning, ending, crossing),
        city, "Memorial Drive crossing", "Temporary crossing exclusion for validation",
        real_clock, real_clock, "controlled_trial", fixture_hash,
    )
    origins = (START, 7841481421, 8766414568)

    def query(point, **extra):
        return {"x": point[0], "y": point[1], "building": "yard_entry", "identity": "visitor", **extra}

    controls = {f"river_{n}": query(graph.positions[n]) for n in origins}
    controls["seam"] = query(graph.positions[SEAM])
    controls["off_map"] = query(PROJECT.transform(-71.1212989, 42.369747))
    controls["step_free"] = query(graph.positions[START], step_free=True)
    middle = graph.segments[min(crossing)].interpolate(.5, normalized=True)
    controls["on_crossing"] = query((middle.x, middle.y))
    controls["direct_morgan"] = query(graph.positions[START], building="morgan_gate")
    phases = (
        ("before_announcement", real_clock, (), None),
        ("announcement_before_crossing", real_clock + timedelta(seconds=30), (event,), None),
        ("active_cut", beginning + timedelta(seconds=1), (event,), None),
        ("ended_without_source_check", ending + timedelta(seconds=1), (event,), "different-check"),
        ("ended_with_same_version_check", ending + timedelta(seconds=2), (event,), fixture_hash),
    )

    def apply(instance, clock, entries, observed_hash):
        instance.reviewed_footway = entries
        instance.last_good = dict(official.saved)
        if observed_hash:
            identifier = reviewed_watch_id(city)
            instance.last_good[identifier] = {"id": identifier, "url": city, "status": "FETCHED",
                                               "claims": (), "checked_at": clock, "hash": observed_hash}

    pairs = {}
    for name, moment, entries, observed in phases:
        for instance in (walk, baseline):
            apply(instance, moment, entries, observed)
        cases = {
            label: {"request": data, "before": brief(baseline.plan(data, now=moment)),
                    "after": brief(walk.plan(data, now=moment))}
            for label, data in controls.items()
        }
        active, snapshot = walk.snapshot(moment)
        pairs[name] = {"clock": moment.isoformat(), "closed_arcs": sorted(active.closed_arcs),
                       "notices": snapshot["events"], "upcoming": snapshot["upcoming"], "cases": cases}

    opened, planned, stopped, held, reopened = [pairs[phase[0]]["cases"] for phase in phases]
    for label in (f"river_{n}" for n in origins):
        assert opened[label]["before"] == opened[label]["after"] and opened[label]["after"]["status"] == "ROUTE"
        assert planned[label]["after"]["status"] == "RESTRICTION_DURING_WALK", planned[label]
        for results in (stopped, held):
            assert results[label]["before"]["status"] == "UNKNOWN_START"
            result = results[label]["after"]
            assert result["status"] == "NO_LEGAL_ROUTE" and result["east_river_restriction"]
            assert result["route"] is None and result["events"][0]["key"] == event.mask.claim_id
        assert reopened[label]["after"]["route"] == opened[label]["after"]["route"]
    for label in ("seam", "off_map", "step_free"):
        for instance in (planned, stopped, held, reopened):
            a, b = instance[label]["before"], instance[label]["after"]
            assert a["status"] == b["status"] == opened[label]["after"]["status"]
            assert a["route"] == b["route"] == opened[label]["after"]["route"]
            assert not b["east_river_restriction"]
    assert stopped["on_crossing"]["after"]["reason"].startswith("The selected segment")
    assert stopped["direct_morgan"]["after"]["status"] == "NO_LEGAL_ROUTE"
    assert set(pairs["ended_without_source_check"]["closed_arcs"]).issuperset(crossing)
    assert crossing.isdisjoint(pairs["ended_with_same_version_check"]["closed_arcs"])

    clock = phases[0][1]
    apply(walk, *phases[0][1:])
    get_snapshot, get_plan = walk.snapshot, walk.plan
    walk.snapshot = lambda *args, **kwargs: get_snapshot(clock, **kwargs)
    walk.plan = lambda data: get_plan(data, now=clock)

    class TestHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *args):
            pass

    browser_results, errors = {}, []
    with ThreadingHTTPServer(("127.0.0.1", 0), TestHandler) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as client:
                browser = client.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1450, "height": 950}, locale="en-US")
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{http.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                page.locator("#eliot-house-advisory summary").click()
                page.get_by_role("button", name="Choose a river-side start").click()
                page.locator("#campus").press("Enter")

                def plan_response(response):
                    return urlsplit(response.url).path == "/walk/plan"

                with page.expect_response(plan_response) as pending:
                    page.get_by_role("button", name="Start walking directions").click()
                open_route = pending.value.json()
                assert open_route["status"] == "ROUTE", brief(open_route)
                page.get_by_text("Mapped route to Morgan Gate", exact=False).wait_for()
                browser_results[phases[0][0]] = brief(open_route)
                for name, moment, entries, observed in phases[1:]:
                    with page.expect_response(plan_response, timeout=20000) as pending:
                        with walk.lock:
                            apply(walk, moment, entries, observed)
                            clock = moment
                    observed_route = pending.value.json()
                    browser_results[name] = brief(observed_route)
                    if name == "ended_with_same_version_check":
                        page.get_by_text("Mapped route to Morgan Gate", exact=False).wait_for()
                        assert observed_route["route"] == open_route["route"]
                        page.screenshot(path=output / "controlled_route_restored.png", animations="disabled")
                    else:
                        if name == "announcement_before_crossing":
                            page.get_by_text("Closure during estimated walk", exact=True).wait_for()
                        else:
                            page.get_by_text("No reachable entrance", exact=True).wait_for()
                        page.get_by_text("Controlled test event", exact=False).wait_for()
                        if name == "ended_without_source_check":
                            page.get_by_text("Reopening pending a source check", exact=False).wait_for()
                        expected = "RESTRICTION_DURING_WALK" if name.startswith("announcement") else "NO_LEGAL_ROUTE"
                        assert observed_route["status"] == expected and not observed_route.get("route"), brief(observed_route)
                        if name == "active_cut":
                            page.screenshot(path=output / "controlled_route_stopped.png", animations="disabled")
                assert not errors, errors
                browser.close()
        finally:
            http.shutdown()

    permit_file = output.parent / "permit_history_raw.json"
    permit_rows = json.loads(permit_file.read_bytes())
    original_route = LineString(opened[f"river_{START}"]["after"]["route"])
    near_address = []
    for row in permit_rows:
        coords = PROJECT.transform(float(row["longitude"]), float(row["latitude"]))
        gap = original_route.distance(Point(coords))
        if gap <= 15:
            near_address.append({"permit": row["id"], "address": row["full_address"], "distance_m": gap,
                                 "administrative_status": row["status"], "text": row["location_description"]})

    receipt = {"actual_source_read": pairs["before_announcement"]["clock"], "controlled_event": True,
               "current_field_status": "UNKNOWN", "graph": graph.version, "physical_crossing": 354210195,
               "crossing_arcs": sorted(crossing), "baseline_sha256": sha256(baseline_file.read_bytes()).hexdigest(),
               "cases_each_phase": len(controls), "pair_results": pairs, "browser": browser_results,
               "browser_errors": errors, "historical_permits_at_most_15_m": near_address,
               "bounded_permit_query_count": len(permit_rows)}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                                        encoding="utf-8")
    print("Five browser phases, eight matched cases per phase, and four known crossing arcs checked.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "baseline", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium", required=True)
    run(cli.parse_args())
