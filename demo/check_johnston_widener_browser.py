"""Replay the published Dec 24 hours and a controlled Johnston closure in /walk."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import dist, fsum, isclose
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(evidence, frozen_file, output, chromium, source_capture):
    evidence, frozen_file, output = (p.resolve() for p in (evidence, frozen_file, output))
    source_capture = source_capture.resolve() if source_capture else None
    from start import Handler, ThreadingHTTPServer
    from harvard_johnston_gate import NAME, NODES, TARGET
    from harvard_live import LiveNavigation, check_source, locally_applicable_claims
    from harvard_navigation import WIDENER_MAIN
    from harvard_notices import NY
    from harvard_yard_publisher import YARD_SCHEDULE_URL

    spec = spec_from_file_location("pre_johnston_widener", frozen_file)
    frozen = module_from_spec(spec)
    sys.modules[spec.name] = frozen
    spec.loader.exec_module(frozen)
    campus = evidence / "official_access_extended"
    connector = evidence / "yard_connection_independent/verified_walking_connector_internal.json"
    if not (campus / "widener_pathways.json").is_file():
        campus = Path(__file__).resolve().parents[1] / "campus-geometry"
        connector = campus / "verified_walking_connector_internal.json"
    options = {
        "crosswalk_network": evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        "campus_sources": campus,
        "jfk_network": evidence / "jfk_connector/reviewed_jfk_final.json",
        "yard_connector": connector,
        "jfk_detour": evidence / "jfk_permit_detour/reviewed_detour_links.json",
        "jfk_eliot_crossing": evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        "east_river": evidence / "stage55_east_river/reviewed_east_river.json",
    }
    app, baseline = LiveNavigation(**options), frozen.LiveNavigation(**options)
    assert app.nav.graph.version == baseline.nav.graph.version
    def decode_day(data):
        return {building: [tuple(datetime.fromisoformat(t) for t in period) for period in periods]
                for building, periods in data.items()}

    if source_capture:
        capture = json.loads(source_capture.read_text(encoding="utf-8"))
        official = capture["rows"]
        capture_at = datetime.fromisoformat(capture["capture_at"])
        for row in official:
            row["checked_at"] = datetime.fromisoformat(row["checked_at"])
            if row["id"] == "D01":
                day, buildings = row["calendar"]
                row["calendar"] = date.fromisoformat(day), decode_day(buildings)
                row["calendar_days"] = {date.fromisoformat(d): decode_day(hours)
                                        for d, hours in row["calendar_days"].items()}
    else:
        source_configs = [row for row in app.sources if row["id"] in {"E05", "V01", "D01"}]
        with ThreadPoolExecutor(max_workers=3) as pool:
            official = tuple(pool.map(check_source, source_configs))
        capture_at = datetime.now(NY)
    assert len(official) == 3 and all(row["status"] == "FETCHED" for row in official), official
    assert all(not row["claims"] for row in official), "This replay freezes publisher schedules only."

    graph = app.nav.graph
    anchor = graph.positions[NODES[0]]

    def query(point=anchor, *, preferred=WIDENER_MAIN, identity="harvard_id", step_free=False):
        return {"x": point[0], "y": point[1], "building": "widener", "identity": identity,
                "step_free": step_free, "preferred_door": preferred}

    def route_fields(row):
        keys = ("status", "gate_names", "distance_m", "route", "door", "reason", "reviewed_osm_gate",
                "native_arc_ids", "gate_legs", "events", "stairs_on_route", "revalidate_at",
                "planned_avoidance", "gate_avoidance")
        return {key: row[key] for key in keys if key in row}

    current_app = LiveNavigation(**options)
    current_app.accept_refresh(official)
    current_status = current_app.snapshot(capture_at)[1]
    current = current_app.plan(query(), now=capture_at)
    if current_status["schedule"]["widener"] == "SCHEDULED_CLOSED":
        assert current["status"] == "BUILDING_CLOSED" and "route" not in current, current

    # The publications are fetched today. The replay advances only their observation stamps.
    # Neither the published gate window nor the library calendar values are replaced.
    replay = datetime(2026, 12, 24, 10, 0, tzinfo=NY)
    clock = replay
    reviewed = app.yard_policy
    assert reviewed and reviewed.start <= replay < reviewed.end, reviewed
    replay_policy = replace(reviewed, observed=replay.date())
    def set_replay(instance, at):
        instance.yard_review.load = lambda: replay_policy
        instance.accept_refresh(tuple({**row, "checked_at": at} for row in official))

    for instance in (app, baseline):
        set_replay(instance, replay)
    replay_status = app.snapshot(replay)[1]
    assert replay_status["schedule"]["widener"] == "SCHEDULED_OPEN", replay_status["schedule"]
    access = replay_status["yard_access"]
    assert access["public_access_posted"] and access["gate_source_check"]["status"] == "PUBLISHED_GATES_MATCH", access
    assert access["public_source_check"]["status"] == "PUBLISHED_DATES_MATCH", access

    samples = (NODES[0], 480693746, 688404541, 663710804, 7631495420)
    pairs = []
    for node in samples:
        request = query(graph.positions[node])
        before, after = (route_fields(instance.plan(request, now=replay)) for instance in (baseline, app))
        assert before["status"] == after["status"] == "ROUTE", (node, before, after)
        assert before["door"]["node"] == after["door"]["node"] == WIDENER_MAIN, (node, before, after)
        assert after["route"][-1] == graph.positions[WIDENER_MAIN] and after["door"]["photo_url"]
        expected = [NAME] if node != samples[-1] else ["Morgan Gate"]
        assert after["gate_names"] == expected, (node, after)
        assert isclose(fsum(dist(a, b) for a, b in zip(after["route"], after["route"][1:])),
                       after["distance_m"], abs_tol=1e-7)
        assert after["distance_m"] <= before["distance_m"], (node, before, after)
        pairs.append({"origin": node, "before": before, "after": after})
    controls = {"step_free": app.plan(query(step_free=True), now=replay),
                "visitor": app.plan(query(identity="visitor"), now=replay)}
    control_app = LiveNavigation(**options)
    for label, at in (("before_hours", replay.replace(hour=8)), ("after_hours", replay.replace(hour=12))):
        set_replay(control_app, at)
        controls[label] = control_app.plan(query(), now=at)
    assert NAME not in controls["step_free"].get("gate_names", ()) and controls["visitor"]["status"] != "ROUTE"
    assert all(controls[label]["status"] == "BUILDING_CLOSED" for label in ("after_hours", "before_hours"))

    starts, ends = replay + timedelta(minutes=3), replay + timedelta(minutes=5)
    notice_text = (f"Johnston Gate will be closed to pedestrians on {starts:%B %d, %Y} "
                   f"from {starts:%I:%M %p} to {ends:%I:%M %p} for maintenance.")
    claims = locally_applicable_claims(notice_text, YARD_SCHEDULE_URL, replay)
    assert len(claims) == 1 and claims[0].key == f"{TARGET}:gate" and claims[0].mode == "foot"
    assert (claims[0].start, claims[0].end) == (starts, ends)
    assert claims[0].reason == "Maintenance", claims[0]
    injected = {"id": "johnston-controlled", "url": YARD_SCHEDULE_URL, "status": "FETCHED",
                "hash": sha256(notice_text.encode()).hexdigest(), "claims": claims}

    north_start, north_end = ends + timedelta(minutes=1), ends + timedelta(minutes=3)
    north_text = (f"Widener Library's main entrance will be closed on {north_start:%B %d, %Y} "
                  f"from {north_start:%I:%M %p} to {north_end:%I:%M %p} for maintenance.")
    north_source = "https://library.harvard.edu/libraries/widener/about/accessibility"
    north_claims = locally_applicable_claims(north_text, north_source, replay)
    assert len(north_claims) == 1 and north_claims[0].key == "widener:door:main", north_claims
    assert (north_claims[0].start, north_claims[0].end) == (north_start, north_end)
    north_injected = {"id": "widener-north-controlled", "url": north_source, "status": "FETCHED",
                      "hash": sha256(north_text.encode()).hexdigest(), "claims": north_claims}

    def refresh(at, instance=app, *, include_north=False):
        rows = (*official, injected, north_injected) if include_north else (*official, injected)
        rows = tuple({**row, "checked_at": at} for row in rows)
        instance.accept_refresh(rows)

    timeline = LiveNavigation(**options)
    safe_departure = starts - timedelta(seconds=40)
    predicted_overlap = starts - timedelta(seconds=7)
    set_replay(timeline, safe_departure)
    refresh(safe_departure, timeline)
    early = timeline.plan(query(), now=safe_departure)
    assert early["gate_names"] == [NAME] and not early.get("planned_avoidance"), early
    assert safe_departure < datetime.fromisoformat(early["revalidate_at"]) < starts
    refresh(predicted_overlap, timeline)
    controls["west_during_forecast"] = timeline.plan(query(graph.positions[samples[-1]]), now=predicted_overlap)
    assert controls["west_during_forecast"]["gate_names"] == ["Morgan Gate"]
    assert not controls["west_during_forecast"].get("planned_avoidance"), controls["west_during_forecast"]
    direct = timeline.plan({**query(), "building": TARGET}, now=predicted_overlap)
    assert direct["status"] == "RESTRICTION_DURING_WALK" and "route" not in direct, direct
    controls["before_predicted_overlap"] = early
    controls["direct_gate_predicted_overlap"] = direct

    snapshot, plan = app.snapshot, app.plan
    app.snapshot = lambda: snapshot(clock)
    app.plan = lambda request: plan(request, now=clock)
    output.mkdir(parents=True, exist_ok=False)
    capture_rows = [{**row, "calendar_days": {day.isoformat(): hours for day, hours in row["calendar_days"].items()}}
                    if row["id"] == "D01" else row for row in official]
    (output / "publisher_capture.json").write_text(json.dumps(
        {"capture_at": capture_at.isoformat(), "rows": capture_rows}, ensure_ascii=False, indent=2,
        default=lambda value: value.isoformat()) + "\n", encoding="utf-8")

    class TrialHandler(Handler):
        def walking(self):
            return app

        def do_GET(self):
            if urlsplit(self.path).path == "/walk/status":
                return self.send(app.snapshot()[1])
            return super().do_GET()

        def send(self, body, mime="application/json", code=200):
            if isinstance(body, dict):
                for view in (body, body.get("source_status", {})):
                    for kind in ("events", "upcoming", "pending_gates", "planned_avoidance", "gate_avoidance"):
                        for event in view.get(kind, ()):
                            if event["key"] in {f"{TARGET}:gate", "widener:door:main"}:
                                event["provenance"] = "controlled_trial"
            return super().send(body, mime, code)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), TrialHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#identity", "harvard_id")
                page.select_option("#destination", "widener")
                canvas = page.locator("#campus")
                bounds = canvas.bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                canvas.click(position={"x": bounds["width"] / 2 + (anchor[0] - 325720) * scale,
                                       "y": bounds["height"] / 2 - (anchor[1] - 4693440) * scale})
                page.evaluate("""() => {
                    const label = document.createElement('aside');
                    label.textContent = 'HISTORICAL PUBLISHED SCHEDULE REPLAY · Dec 24, 2026';
                    label.style.cssText = 'position:fixed;bottom:8px;right:10px;background:#152335;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                    document.body.append(label);
                }""")

                def planning(response):
                    return urlsplit(response.url).path == "/walk/plan"

                def wait_photo(route, door=WIDENER_MAIN):
                    assert route["status"] == "ROUTE" and route["door"]["node"] == door, route
                    page.wait_for_function("src => [...document.images].some(img => "
                                           "img.getAttribute('src') === src && img.naturalWidth > 0)",
                                           arg=route["door"]["photo_url"])

                def entrance_states(*states):
                    page.wait_for_function("states => JSON.stringify([...document.querySelectorAll('#entrance-list li')]"
                                           ".map(row => row.dataset.state)) === JSON.stringify(states)", arg=states)

                entrance_states("reference", "reference")
                page.locator("#step-free").check()
                entrance_states("steps", "reference")
                page.locator("#step-free").uncheck()
                page.select_option("#identity", "visitor")
                entrance_states("identity", "reference")
                page.select_option("#identity", "harvard_id")

                with page.expect_response(planning) as entry:
                    page.get_by_role("button", name="Start walking directions").click()
                first = entry.value.json()
                wait_photo(first)
                assert first["gate_names"] == [NAME], first
                entrance_states("selected", "reference")
                page.screenshot(path=output / "johnston_widener_north.png")
                with page.expect_response(planning) as forecast:
                    clock = predicted_overlap
                    refresh(clock)
                second = forecast.value.json()
                wait_photo(second)
                assert second["gate_names"] == ["Morgan Gate"] and second["door"] == first["door"], second
                assert [event["key"] for event in second["planned_avoidance"]] == [f"{TARGET}:gate"], second
                assert second["planned_avoidance"][0]["start"] == starts.isoformat(), second
                assert "deferred_gate_notices" not in second
                page.get_by_text("This route avoids a planned restriction", exact=False).wait_for()
                page.get_by_text("Controlled test event", exact=False).wait_for()
                maintenance = page.locator("#route-summary").get_by_role("link", name="Johnston Gate · Maintenance")
                maintenance.wait_for()
                page.screenshot(path=output / "controlled_forecast_morgan_same_door.png")
                with page.expect_response(planning) as active:
                    clock = starts + timedelta(seconds=2)
                    refresh(clock)
                third = active.value.json()
                wait_photo(third)
                assert third["route"] == second["route"] and third["door"] == first["door"], third
                assert [event["key"] for event in third["gate_avoidance"]] == [f"{TARGET}:gate"], third
                assert not third.get("planned_avoidance"), third
                page.get_by_text("Controlled test event", exact=False).wait_for()
                maintenance.wait_for()
                page.screenshot(path=output / "controlled_morgan_same_door.png")
                with page.expect_response(planning) as recovery:
                    clock = ends + timedelta(seconds=2)
                    refresh(clock)
                fourth = recovery.value.json()
                wait_photo(fourth)
                assert (fourth["gate_names"], fourth["route"], fourth["door"]) == ([NAME], first["route"], first["door"]), fourth
                assert not fourth.get("planned_avoidance") and not fourth.get("gate_avoidance"), fourth
                maintenance.wait_for(state="hidden")
                with page.expect_response(planning) as north_closed:
                    clock = north_start + timedelta(seconds=2)
                    refresh(clock, include_north=True)
                fifth = north_closed.value.json()
                wait_photo(fifth, door=1727)
                assert fifth["arrival_scope"] == "entrance_approach", fifth
                entrance_states("restricted", "approach")
                assert [item["node"] for item in fifth["source_status"]["entrance_options"]["widener"]] == [WIDENER_MAIN, 1727]
                page.screenshot(path=output / "widener_restricted_north_south_approach.png")
                with page.expect_response(planning) as north_reread:
                    clock = north_end + timedelta(seconds=2)
                    refresh(clock, include_north=True)
                sixth = north_reread.value.json()
                wait_photo(sixth, door=1727)
                entrance_states("reference", "approach")
                assert sixth["route"] == fifth["route"], sixth
                with page.expect_response(planning) as library_closed:
                    clock = replay.replace(hour=12)
                    refresh(clock, include_north=True)
                seventh = library_closed.value.json()
                assert seventh["status"] == "BUILDING_CLOSED" and "route" not in seventh, seventh
                entrance_states("closed", "closed")
                assert page.locator("#entrance-list [data-state='selected']").count() == 0
                page.screenshot(path=output / "widener_both_entrances_library_closed.png")
                page.locator("#entrance-options summary").click()
                assert page.locator("#entrance-list a:visible").count() == 2
                page.locator("#entrance-options").screenshot(path=output / "widener_entrance_list_closed.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    receipt = {
        "capture_at": capture_at.isoformat(), "publisher_inputs_from_saved_capture": source_capture is not None,
        "captured_official_status": current_status,
        "real_current_request": route_fields(current), "replay_at": replay.isoformat(),
        "published_schedule_replayed": True, "replayed_observation_clock": True,
        "gate_and_library_field_states_verified": False, "graph_version": graph.version,
        "frozen_source_sha256": sha256(frozen_file.read_bytes()).hexdigest(), "paired_routes": pairs,
        "controls": {label: route_fields(row) for label, row in controls.items()},
        "maintenance_test_notice": notice_text, "north_door_test_notice": north_text,
        "browser_photo_loaded_for_all_six_routes": True,
        "forecast_query_at": predicted_overlap.isoformat(), "maintenance_window_starts": starts.isoformat(),
        "browser": {label: route_fields(row) for label, row in
                    (("published_schedule", first), ("controlled_forecast", second), ("controlled_close", third),
                     ("controlled_reread", fourth))},
        "entrance_map": {label: {"route_result": route_fields(row), "locations": row["source_status"]["entrance_options"]["widener"]}
                         for label, row in (("north_selected", first), ("north_restricted", fifth),
                                            ("north_restored_south_retained", sixth), ("library_closed", seventh))},
        "entrance_map_controls": ["north steps requested", "visitor at north", "both entries closed but visible"],
    }
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Widener status at capture:", current["status"])
    print("Same north door in browser:", *(round(row["distance_m"], 3) for row in (first, second, third, fourth)))
    print("Entrance map after north restriction and reread:", fifth["door"]["node"], sixth["door"]["node"], seventh["status"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "frozen_file", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium")
    cli.add_argument("--source-capture", type=Path)
    run(*vars(cli.parse_args()).values())
