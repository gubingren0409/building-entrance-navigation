"""Replay a door and a street restriction together through the Harvard walking UI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import importlib.util
import json
from math import dist
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def brief(result):
    fields = ("status", "reason", "distance_m", "route", "door", "gate_names", "gate_legs",
              "native_arc_ids", "arc_ids", "stairs_on_route", "yard_map_join", "revalidate_at",
              "events", "planned_avoidance", "east_river_restriction")
    return {key: result.get(key) for key in fields}


def run(args):
    evidence, frozen, output = args.evidence.resolve(), args.baseline.resolve(), args.output.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_graph import PROJECT
    from harvard_live import locally_applicable_claims
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notice_state import reviewed_watch_id
    from harvard_notices import NY
    from harvard_reviewed_footway import ReviewedClosure
    from harvard_scoped_footway_masks import ScopedFootwayMask

    output.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("stage57_previous", frozen)
    previous = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = previous
    spec.loader.exec_module(previous)
    east = evidence / "stage55_east_river/reviewed_east_river.json"
    live = current_navigation(evidence, east_river=east)
    old = previous.LiveNavigation(
        crosswalk_network=evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        campus_sources=evidence / "official_access_extended",
        jfk_network=evidence / "jfk_connector/reviewed_jfk_final.json",
        yard_connector=evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        jfk_detour=evidence / "jfk_permit_detour/reviewed_detour_links.json",
        jfk_eliot_crossing=evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        east_river=east,
    )
    with ThreadPoolExecutor(max_workers=3) as workers:
        reads = [workers.submit(f) for f in (live.refresh, live.refresh_sidewalk_permits, live.refresh_house_advisory)]
        for read in reads:
            read.result()
    official = live.read_sources()
    observed = datetime.now(NY)
    _, actual = live.snapshot(observed)
    assert actual["schedule"]["widener"] == "SCHEDULED_CLOSED", actual["schedule"]
    assert actual["yard_access"]["public_access_posted"], actual["yard_access"]
    base = observed.replace(second=0, microsecond=0) + timedelta(minutes=1)
    close_south = base + timedelta(minutes=4)
    close_north = base + timedelta(minutes=7)
    door_end = base + timedelta(minutes=42)
    door_url = "https://library.harvard.edu/libraries/widener/about/accessibility"
    city_url = "https://www.cambridgema.gov/gis/gisdatadictionary/traffic/traffic_pavementmarkings"
    days = base.strftime("%B %d, %Y")
    texts = {
        "south": (f"The Massachusetts Avenue entrance of Widener Library will be closed on {days} from "
                  f"{close_south:%I:%M %p} to {door_end:%I:%M %p}."),
        "north": (f"Widener Library's main entrance will be closed on {days} from "
                  f"{close_north:%I:%M %p} to {door_end:%I:%M %p}."),
    }
    door_observed = base + timedelta(seconds=30)
    claims = {key: tuple(locally_applicable_claims(text, door_url, door_observed)) for key, text in texts.items()}
    assert [c.key for c in claims["south"]] == ["widener:door:mass_ave"]
    assert [c.key for c in claims["north"]] == ["widener:door:main"]
    assert claims["south"][0].start == close_south and claims["north"][0].start == close_north
    assert claims["south"][0].end == door_end and claims["north"][0].end == door_end

    graph = live.nav.graph
    assert graph.version == old.nav.graph.version and live.widener_north_join
    edges = frozenset(graph.by_way[354210195]) & graph.east_river_arcs
    assert len(edges) == 4
    road_end = base + timedelta(minutes=6)
    fixture_hash = sha256(b"Stage 57 controlled crossing and entrance interaction").hexdigest()
    crossing = ReviewedClosure(
        ScopedFootwayMask("controlled:east-signal-and-widener", graph.version,
                          close_south + timedelta(seconds=10), road_end, edges),
        city_url, "Memorial Drive crossing", "Crossing restriction for the combined control",
        observed, observed, "controlled_trial", fixture_hash,
    )
    phases = (
        ("open", base, (), False, False),
        ("south_announced", door_observed, ("south",), False, False),
        ("south_active", close_south + timedelta(seconds=1), ("south",), False, False),
        ("road_and_south_active", close_south + timedelta(seconds=20), ("south",), True, False),
        ("road_rechecked", road_end + timedelta(seconds=2), ("south",), True, True),
        ("both_doors_active", close_north + timedelta(seconds=1), ("south", "north"), True, True),
    )
    origins = (7629147477, 7841481421, 8766414568)
    north, south = 8723387673, 1727

    def request(xy, **extra):
        return {"x": xy[0], "y": xy[1], "building": "widener", "identity": "harvard_id", **extra}

    samples = {f"river_{n}": request(graph.positions[n]) for n in origins}
    xy = graph.positions[origins[-1]]
    samples["visitor"] = request(xy, identity="visitor")
    samples["step_free"] = request(xy, step_free=True)
    samples["outside_coverage"] = request(PROJECT.transform(-71.1212989, 42.369747))
    samples["morgan_interior"] = request(live.surveyed.graph.positions[live.surveyed.morgan_threshold])
    actual_closed = brief(live.plan(samples["river_8766414568"], now=observed))
    assert actual_closed["status"] == "BUILDING_CLOSED"

    def configure(instance, moment, selected, road, refreshed):
        instance.rows, instance.last_good, instance.verified_releases = official.rows, dict(official.saved), official.releases
        instance.reviewed_footway = (crossing,) if road else ()
        instance.sidewalk_permits, instance.house_advisory = official.permits, official.house_advisory
        controlled_calendar = {
            "id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED", "claims": (),
            "checked_at": base, "calendar": (base.date(), {"widener": [(base, base + timedelta(hours=2))]}),
        }
        synthetic = {"id": "stage57-controlled-entrance", "status": "FETCHED", "url": door_url,
                     "checked_at": moment, "claims": tuple(c for key in selected for c in claims[key])}
        instance.accept_refresh((*[r for r in official.rows if r["id"] != "D01"], controlled_calendar, synthetic))
        if refreshed:
            key = reviewed_watch_id(city_url)
            instance.last_good[key] = {"id": key, "status": "FETCHED", "url": city_url, "claims": (),
                                       "checked_at": road_end + timedelta(seconds=1), "hash": fixture_hash}

    results = {}
    for label, *state in phases:
        for instance in (old, live):
            configure(instance, *state)
        moment = state[0]
        rows = {label: {"before": brief(old.plan(request, now=moment)),
                        "after": brief(live.plan(request, now=moment))}
                for label, request in samples.items()}
        graph_state, src = live.snapshot(moment)
        results[label] = {"time": moment.isoformat(), "closed_arcs": sorted(graph_state.closed_arcs),
                          "door_mask": sorted(graph_state.closed_doors), "cases": rows, "events": src["events"]}
    opened, announced, active, blocked, restored, both = [results[t[0]]["cases"] for t in phases]
    for label in (f"river_{node}" for node in origins):
        assert opened[label]["before"] == opened[label]["after"]
        assert opened[label]["after"]["door"]["node"] == south
        for row in (announced[label], active[label], restored[label]):
            route = row["after"]
            assert row["before"]["status"] != "ROUTE", row["before"]
            assert route["status"] == "ROUTE" and route["door"]["node"] == north
            assert route["stairs_on_route"] > 0 and route["gate_names"] == ["Morgan Gate"]
            assert abs(sum(dist(a, b) for a, b in zip(route["route"], route["route"][1:]))
                       - route["distance_m"]) < 1e-6
        assert active[label]["after"]["route"] == restored[label]["after"]["route"]
        assert blocked[label]["after"]["status"] == "NO_LEGAL_ROUTE" and blocked[label]["after"]["route"] is None
        assert {item["key"] for item in blocked[label]["after"]["events"]} == {
            "widener:door:mass_ave", "controlled:east-signal-and-widener"}
        assert both[label]["after"]["status"] == "ENTRANCE_UNAVAILABLE"
    for label in ("step_free", "visitor", "outside_coverage"):
        assert all(result["cases"][label]["after"]["status"] != "ROUTE" for result in results.values())
    assert all(result["cases"]["outside_coverage"]["after"]["status"] == "UNKNOWN_START"
               for result in results.values())

    def mark_control(view):
        for field in ("events", "upcoming", "planned_avoidance"):
            for item in view.get(field, ()):
                if item.get("source") == door_url and item.get("scope") == "door":
                    item["provenance"] = "controlled_trial"

    clock = base
    configure(live, *phases[0][1:])
    snapshot, plan = live.snapshot, live.plan
    live.snapshot = lambda: snapshot(clock)
    live.plan = lambda query: plan(query, now=clock)

    class TrialHandler(Handler):
        def walking(self):
            return live

        def send(self, body, mime="application/json", code=200):
            if isinstance(body, dict):
                mark_control(body)
                mark_control(body.get("source_status", {}))
            return super().send(body, mime, code)

        def log_message(self, *args):
            pass

    browser_data, errors = {}, []
    with ThreadingHTTPServer(("127.0.0.1", 0), TrialHandler) as http:
        runner = Thread(target=http.serve_forever, daemon=True)
        runner.start()
        try:
            with sync_playwright() as client:
                browser = client.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1450, "height": 950}, locale="en-US")
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{http.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                page.locator("#eliot-house-advisory summary").click()
                page.get_by_role("button", name="Choose a river-side start").click()
                page.locator("#campus").press("Enter")

                def is_plan(response):
                    return urlsplit(response.url).path == "/walk/plan"

                def load_photo():
                    page.locator("#arrival img").wait_for()
                    page.wait_for_function("document.querySelector('#arrival img')?.naturalWidth > 0")

                with page.expect_response(is_plan) as first:
                    page.get_by_role("button", name="Start walking directions").click()
                initial = first.value.json()
                assert initial["status"] == "ROUTE" and initial["door"]["node"] == south
                load_photo()
                browser_data["open"] = brief(initial)
                for label, moment, selected, road, refreshed in phases[1:]:
                    with page.expect_response(is_plan, timeout=20000) as response:
                        configure(live, moment, selected, road, refreshed)
                        clock = moment
                    value = response.value.json()
                    browser_data[label] = brief(value)
                    if label in {"road_and_south_active", "both_doors_active"}:
                        expected = "NO_LEGAL_ROUTE" if road and not refreshed else "ENTRANCE_UNAVAILABLE"
                        assert value["status"] == expected and not value.get("route"), brief(value)
                        page.get_by_text("Controlled test event", exact=False).first.wait_for()
                        if not refreshed:
                            page.get_by_text("No reachable entrance", exact=True).wait_for()
                            page.evaluate("window.scrollTo(0, 0)")
                            page.screenshot(path=output / "road_and_door_block.png", animations="disabled")
                    else:
                        assert value["status"] == "ROUTE" and value["door"]["node"] == north, brief(value)
                        load_photo()
                        if label == "south_announced":
                            page.get_by_text("Entrance changed", exact=False).wait_for()
                            page.evaluate("window.scrollTo(0, 0)")
                            page.screenshot(path=output / "controlled_north_switch.png", animations="disabled")
                            page.locator("#arrival").screenshot(path=output / "north_door_photo.png",
                                                               animations="disabled")
                assert browser_data["south_active"]["route"] == browser_data["road_rechecked"]["route"]
                assert not errors, errors
                browser.close()
        finally:
            http.shutdown()
            runner.join(timeout=5)

    audit = {
        "real_source_checked_at": observed.isoformat(), "real_calendar": actual["schedule"],
        "real_yard_access": actual["yard_access"], "real_widener_request": actual_closed,
        "controlled_calendar": True, "controlled_restrictions": True, "test_notice_texts": texts,
        "input_origins": list(origins), "map_registration": live.widener_north_join.public_record(),
        "original_sha256": sha256(frozen.read_bytes()).hexdigest(), "cases_per_phase": len(samples),
        "paired": results, "browser": browser_data, "browser_errors": errors,
    }
    (output / "receipt.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                        encoding="utf-8")
    print("Matched Widener fallback, road interruption, restoration, and north-door photo verified.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "baseline", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium", required=True)
    run(cli.parse_args())
