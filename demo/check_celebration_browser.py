"""Verify official archive intake and run labeled October 30 routing replay."""
import argparse
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from shapely.geometry import LineString, Point


def run(evidence, output, chromium):
    evidence, output = evidence.resolve(), output.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_celebration_archive import CELEBRATION_ID, CELEBRATION_URL, celebration_claims
    from harvard_live import LiveNavigation, PageText, check_source, fetch_source_html, locally_applicable_claims
    from harvard_notices import NY

    folder = evidence / "stage62_harvard_event"
    spec = spec_from_file_location("stage61_frozen_live", folder / "frozen_harvard_live.py")
    frozen = module_from_spec(spec)
    sys.modules[spec.name] = frozen
    spec.loader.exec_module(frozen)
    options = {
        "crosswalk_network": evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        "campus_sources": evidence / "official_access_extended",
        "jfk_network": evidence / "jfk_connector/reviewed_jfk_final.json",
        "yard_connector": evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        "jfk_detour": evidence / "jfk_permit_detour/reviewed_detour_links.json",
        "jfk_eliot_crossing": evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        "east_river": evidence / "stage55_east_river/reviewed_east_river.json",
    }
    app, baseline = LiveNavigation(**options), frozen.LiveNavigation(**options)
    raw = folder / "e08_public_web_client.html"
    if raw.exists():
        body, encoding = raw.read_bytes(), "utf-8"
    else:
        body, encoding, _ = fetch_source_html(CELEBRATION_URL, exact_url=True, public_client=True)
    origin_digest = sha256(body).hexdigest()
    parser = PageText()
    parser.feed(body.decode(encoding))
    plain = parser.text()

    def october(hour, minute=0):
        return datetime(2026, 10, 30, hour, minute, tzinfo=NY)

    entry, theatre = celebration_claims(plain, october(13, 45))
    assert (entry.start, entry.end, theatre.start, theatre.end) == (october(14), None, october(18), october(18, 30))
    assert not locally_applicable_claims(plain, CELEBRATION_URL, october(13, 45))
    origin = next(row for row in app.sources if row["id"] == CELEBRATION_ID)
    publication = check_source(origin)
    assert publication["status"] == "FETCHED" and not publication["claims"], publication
    assert publication["celebration_history"]["entry_end"] is None
    assert publication["celebration_history"]["theatre_end"] == october(18, 30).isoformat()
    checked = publication["checked_at"]
    app.accept_refresh((publication,))
    current_state, current_status = app.snapshot(checked)
    assert current_status["celebration_history"] and not current_state.events and not current_status["upcoming"]

    historical_intake = {"id": CELEBRATION_ID, "url": CELEBRATION_URL, "status": "FETCHED",
                         "checked_at": october(13, 45), "hash": origin_digest, "claims": (entry, theatre)}
    legacy_sources = replace(app.read_sources(), rows=(), saved={CELEBRATION_ID: historical_intake})
    old_state, old_status = app.evaluate_sources(legacy_sources, checked)
    assert not old_state.events and not old_status["upcoming"] and not old_state.uncertain

    live_sources = app.read_sources
    baseline_sources = baseline.read_sources
    state_boundary = app.surveyed.yard_area
    graph = app.nav.graph
    assert graph.version == baseline.nav.graph.version
    inside = [node for node, point in graph.positions.items() if state_boundary.contains(Point(point))]
    assert inside

    def replay_sources(now, read):
        # Historical source availability and opening hours are explicit controls.
        hours = {"widener": [(october(12), october(22))], "lamont": [], "houghton": []}
        calendar = {"id": "D01", "url": "https://library.harvard.edu/visit/hours", "status": "FETCHED",
                    "hash": "controlled-hours", "checked_at": now, "claims": (), "calendar": (now.date(), hours)}
        return replace(read(), rows=(calendar,), saved={}, copies=(historical_intake,))

    clock = october(17, 45)
    app.read_sources = lambda: replay_sources(clock, live_sources)
    baseline.read_sources = lambda: replay_sources(clock, baseline_sources)

    def query(point, identity="harvard_id", building="widener"):
        return {"x": point[0], "y": point[1], "building": building, "identity": identity, "step_free": False}

    def plan(node, identity="harvard_id", building="widener", *, engine=app):
        return engine.plan(query(graph.positions[node], identity, building), now=clock)

    def compact(result):
        return {k: result[k] for k in ("status", "reason", "door", "route", "distance_m", "events", "yard_entry_scope")
                if k in result}

    candidates = sorted(inside, key=lambda node: Point(graph.positions[node]).distance(Point(325718, 4693510)))
    gained = []
    for node in candidates:
        before, after = plan(node, engine=baseline), plan(node)
        if before["status"] != "GATE_ACCESS_UNCERTAIN" or after.get("yard_entry_scope") != "ROUTE_STAYS_INSIDE_YARD":
            continue
        line = LineString([graph.positions[node], *after["route"]])
        assert state_boundary.contains(line) and not state_boundary.boundary.intersects(line)
        if not app.nav.theatre.intersects(line):
            gained.append((node, before, after))
            break
    assert gained, "No unchanged-graph comparison demonstrates a valid interior route"
    interior_node, before, first = gained[0]
    assert any(row["key"] == "yard:yard_entry" for row in first["events"])
    outside = 7631495420
    assert not state_boundary.covers(Point(graph.positions[outside]))
    external = plan(outside)
    assert external["status"] == "GATE_ACCESS_UNCERTAIN" and not external.get("route"), external
    assert plan(outside, "visitor")["status"] != "ROUTE"
    assert plan(interior_node, "visitor")["status"] != "ROUTE"
    assert plan(interior_node, building="lamont")["status"] == "BUILDING_CLOSED"

    theatre_node = next(node for node in candidates if app.nav.theatre.contains(Point(graph.positions[node]))
                        and plan(node)["status"] == "ROUTE")
    clock = october(18, 10)
    theatre_blocked = plan(theatre_node)
    assert theatre_blocked["status"] == "START_IN_RESTRICTED_AREA", theatre_blocked
    assert plan(interior_node)["status"] == "ROUTE"
    clock = october(18, 30)
    theatre_elapsed = plan(theatre_node)
    assert theatre_elapsed["status"] == "ROUTE" and theatre_elapsed.get("yard_entry_scope"), theatre_elapsed
    clock = october(19, 30)
    assert plan(outside)["status"] == "GATE_ACCESS_UNCERTAIN"

    clock = october(17, 45)
    snapshot, route = app.snapshot, app.plan
    app.snapshot = lambda: snapshot(clock)
    app.plan = lambda request: route(request, now=clock)

    class ReplayHandler(Handler):
        def walking(self):
            return app

        def log_message(self, *_):
            pass

    output.mkdir(parents=True, exist_ok=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as browser_driver:
                browser = browser_driver.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                # Mark images as historical replay within the image itself.
                page.evaluate("""() => {
                    const label = document.createElement('div');
                    label.textContent = 'Historical replay · Oct 30, 2026 · 5:45 p.m. ET · Controlled hours';
                    label.style.cssText = 'position:fixed;left:16px;bottom:16px;background:#741b35;color:white;padding:10px 14px;z-index:2147483647;border-radius:8px;font:14px system-ui';
                    document.body.append(label);
                }""")
                campus = page.locator("#campus")
                bounds = campus.bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                x, y = graph.positions[interior_node]
                campus.click(position={"x": bounds["width"] / 2 + (x - 325720) * scale,
                                       "y": bounds["height"] / 2 - (y - 4693440) * scale})

                with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan") as planned:
                    page.get_by_role("button", name="Start walking directions").click()
                browser_result = planned.value.json()
                assert browser_result["status"] == "ROUTE" and browser_result.get("yard_entry_scope"), browser_result
                page.get_by_text("This walk stays inside the Yard.", exact=False).first.wait_for()
                page.screenshot(path=output / "interior_widener_replay.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            thread.join()

    record = {"controls": "Retrospective clock, notice availability, hours and selected identity; no field observation",
              "raw_official_html_sha256": origin_digest, "official_retrieval": current_status["celebration_history"],
              "actual_checked_at": checked.isoformat(), "retrieval_method": publication.get("retrieval_method"),
              "historical_claims_in_current_state": len(current_state.events),
              "historical_claims_with_legacy_saved_row": len(old_state.events), "native_graph_version": graph.version,
              "interior_node": interior_node, "before": compact(before), "interior_route": compact(first),
              "external_refusal": compact(external), "theatre_node": theatre_node,
              "theatre_during_window": compact(theatre_blocked), "theatre_after_posted_end": compact(theatre_elapsed),
              "admission_at_program_end": "GATE_ACCESS_UNCERTAIN", "browser": compact(browser_result)}
    (output / "receipt.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Official archive and Chromium replay verified", interior_node, theatre_node, round(first["distance_m"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium")
    run(*vars(parser.parse_args()).values())
