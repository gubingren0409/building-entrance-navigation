"""Verify the published Wadsworth entry and a controlled gate window in Chromium."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import dist, fsum, isclose
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(evidence, frozen_file, output, chromium):
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation, check_source, locally_applicable_claims
    from harvard_notices import NY
    from harvard_wadsworth_gate import NAME, NODES, TARGET
    from harvard_yard_publisher import YARD_SCHEDULE_URL

    output.mkdir(parents=True, exist_ok=False)
    spec = spec_from_file_location("stage61_frozen_live", frozen_file)
    baseline = module_from_spec(spec)
    sys.modules[spec.name] = baseline
    spec.loader.exec_module(baseline)
    options = {
        "crosswalk_network": evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        "campus_sources": evidence / "official_access_extended",
        "jfk_network": evidence / "jfk_connector/reviewed_jfk_final.json",
        "yard_connector": evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        "jfk_detour": evidence / "jfk_permit_detour/reviewed_detour_links.json",
        "jfk_eliot_crossing": evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        "east_river": evidence / "stage55_east_river/reviewed_east_river.json",
    }
    app, previous = LiveNavigation(**options), baseline.LiveNavigation(**options)
    with ThreadPoolExecutor(max_workers=3) as pool:
        official = tuple(pool.map(check_source, (s for s in app.sources if s["id"] in {"E05", "V01", "D01"})))
    assert len(official) == 3 and all(row["status"] == "FETCHED" for row in official), official
    app.accept_refresh(official)
    previous.accept_refresh(official)
    current = datetime.now(NY)
    status = app.snapshot(current)[1]
    assert status["yard_access"]["gate_source_check"]["status"] == "PUBLISHED_GATES_MATCH", status["yard_access"]
    assert status["yard_access"]["public_source_check"]["status"] == "PUBLISHED_DATES_MATCH"
    crossing = app.wadsworth_gate
    graph = app.nav.graph
    assert crossing and graph.version == previous.nav.graph.version
    sample_nodes = (7631495420, 7631495421, 7631495408, 480693746, 8766414568, 7841481421, 7628615195)

    def query(point, *, destination="yard_entry", step_free=False):
        return {"x": point[0], "y": point[1], "building": destination,
                "identity": "visitor", "step_free": step_free}

    def brief(route):
        return {key: route.get(key) for key in ("status", "gate_names", "distance_m", "door", "reason",
                                                 "native_arc_ids", "reviewed_osm_gate", "gate_legs",
                                                 "route", "revalidate_at", "gate_selection", "events")}

    comparisons = []
    for origin in sample_nodes:
        for step_free in (False, True):
            request = query(graph.positions[origin], step_free=step_free)
            before, after = (brief(instance.plan(request, now=current)) for instance in (previous, app))
            if step_free:
                assert before == after, (origin, before, after)
            elif after["gate_names"] == [NAME]:
                assert tuple(after["reviewed_osm_gate"]["ordered_osm_nodes"]) == NODES
                assert after["route"][-3:] == list(crossing.points)
                geometric = fsum(dist(a, b) for a, b in zip(after["route"], after["route"][1:]))
                assert isclose(geometric, after["distance_m"], abs_tol=1e-7)
                if before["distance_m"] is not None:
                    assert after["distance_m"] < before["distance_m"]
            comparisons.append({"origin": origin, "step_free": step_free, "before": before, "after": after})

    anchor = graph.positions[7631495420]
    chosen = query(anchor)
    assert app.plan(chosen, now=current)["gate_names"] == [NAME]
    indoor = query(graph.positions[NODES[-1]])
    assert app.plan(indoor, now=current)["status"] == "ALREADY_INSIDE_YARD"
    assert app.plan(query(anchor, destination=TARGET, step_free=True), now=current)["status"] == "GATE_ACCESS_UNCERTAIN"

    # Actual network reads establish the publisher-approved winter context above.
    # The following timed closure and the timeline are controlled.
    base = current.replace(second=0, microsecond=0) + timedelta(minutes=1)
    starts, ends = base + timedelta(minutes=1), base + timedelta(minutes=3)
    sentence = (f"Wadsworth Gate will be closed to pedestrians on {starts:%B %d, %Y} "
                f"from {starts:%I:%M %p} to {ends:%I:%M %p} for maintenance.")
    claims = locally_applicable_claims(sentence, YARD_SCHEDULE_URL, base)
    assert len(claims) == 1 and claims[0].key == f"{TARGET}:gate"
    assert claims[0].start == starts and claims[0].end == ends and claims[0].mode == "foot"
    synthetic = {"id": "wadsworth-controlled", "url": YARD_SCHEDULE_URL, "status": "FETCHED",
                 "hash": sha256(sentence.encode()).hexdigest(), "claims": claims}
    clock = base
    snapshot, plan = app.snapshot, app.plan
    app.snapshot = lambda: snapshot(clock)
    app.plan = lambda request: plan(request, now=clock)

    class TrialHandler(Handler):
        def walking(self):
            return app

        def do_GET(self):
            if urlsplit(self.path).path == "/walk/status":
                view = app.snapshot()[1]
                for name in ("events", "upcoming"):
                    for event in view.get(name, ()):
                        if event["key"] == f"{TARGET}:gate":
                            event["provenance"] = "controlled_trial"
                return self.send(view)
            return super().do_GET()

        def send(self, body, mime="application/json", code=200):
            if isinstance(body, dict):
                for view in (body, body.get("source_status", {})):
                    for event in view.get("events", ()):
                        if event["key"] == f"{TARGET}:gate":
                            event["provenance"] = "controlled_trial"
            return super().send(body, mime, code)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), TrialHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                chromium_browser = engine.chromium.launch(executable_path=chromium)
                page = chromium_browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#identity", "visitor")
                page.select_option("#destination", "yard_entry")
                canvas = page.locator("#campus")
                bounds = canvas.bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                canvas.click(position={"x": bounds["width"] / 2 + (anchor[0] - 325720) * scale,
                                       "y": bounds["height"] / 2 - (anchor[1] - 4693440) * scale})

                def planned(response):
                    return urlsplit(response.url).path == "/walk/plan"

                with page.expect_response(planned) as initial:
                    page.get_by_role("button", name="Start walking directions").click()
                first = initial.value.json()
                assert first["status"] == "ROUTE" and first["gate_names"] == [NAME], first
                page.get_by_text("Wadsworth Gate · Yard-side path", exact=True).wait_for()
                page.screenshot(path=output / "published_wadsworth_route.png")

                with page.expect_response(planned) as diverted:
                    clock = starts + timedelta(seconds=2)
                    app.accept_refresh((*official, {**synthetic, "checked_at": clock}))
                second = diverted.value.json()
                assert second["status"] == "ROUTE" and second["gate_names"] != [NAME], second
                assert second["distance_m"] > first["distance_m"]
                page.get_by_text("Controlled test event", exact=False).wait_for()
                page.screenshot(path=output / "controlled_gate_change.png")

                with page.expect_response(planned) as recovered:
                    clock = ends + timedelta(seconds=2)
                    app.accept_refresh((*official, {**synthetic, "checked_at": clock}))
                third = recovered.value.json()
                assert third["status"] == "ROUTE" and third["gate_names"] == [NAME], third
                assert third["route"] == first["route"] and third["distance_m"] == first["distance_m"]
                assert not errors, errors
                chromium_browser.close()
        finally:
            server.shutdown()
            worker.join()
    receipt = {"real_official_status": status, "same_native_graph_version": graph.version,
               "comparisons": comparisons, "browser": {"published": brief(first), "controlled_close": brief(second),
                                                        "controlled_reread": brief(third)},
               "controls": {"text": sentence, "fixture_clock": base.isoformat(),
                            "closure_and_reread": "controlled only", "step_free_at_wadsworth": "unverified"}}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf8")
    print("Verified Wadsworth entry, controlled reroute and recovery",
          round(first["distance_m"], 3), round(second["distance_m"], 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("evidence", "frozen_file", "output"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--chromium")
    run(*vars(parser.parse_args()).values())
