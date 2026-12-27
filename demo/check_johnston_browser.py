"""Verify Johnston entry from current official sources and a controlled closure."""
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
    evidence, frozen_file, output = (path.resolve() for path in (evidence, frozen_file, output))
    from start import Handler, ThreadingHTTPServer
    from harvard_johnston_gate import NAME, NODES, TARGET
    from harvard_live import LiveNavigation, check_source, locally_applicable_claims
    from harvard_notices import NY
    from harvard_yard_publisher import YARD_SCHEDULE_URL

    spec = spec_from_file_location("pre_johnston_live", frozen_file)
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
    with ThreadPoolExecutor(max_workers=3) as pool:
        official = tuple(pool.map(check_source, (row for row in app.sources if row["id"] in {"E05", "V01", "D01"})))
    assert len(official) == 3 and all(row["status"] == "FETCHED" for row in official), official
    app.accept_refresh(official)
    baseline.accept_refresh(official)
    now = datetime.now(NY)
    state, status = app.snapshot(now)
    access = status["yard_access"]
    assert access["gate_source_check"]["status"] == "PUBLISHED_GATES_MATCH", access
    assert access["public_source_check"]["status"] == "PUBLISHED_DATES_MATCH", access
    assert access["public_access_posted"] and "Johnston" in access["mapped_connections"]
    gate = app.johnston_gate
    graph = app.nav.graph
    assert gate and graph.version == baseline.nav.graph.version

    def query(point, *, step_free=False, target="yard_entry"):
        return {"x": point[0], "y": point[1], "building": target, "identity": "visitor", "step_free": step_free}

    def route_fields(row):
        keys = ("status", "gate_names", "distance_m", "route", "door", "reason", "reviewed_osm_gate",
                "native_arc_ids", "gate_legs", "gate_selection", "events", "step_free_unverified", "revalidate_at")
        return {k: row[k] for k in keys if k in row}

    anchor = graph.positions[NODES[0]]
    chosen = app.plan(query(anchor), now=now)
    original = baseline.plan(query(anchor), now=now)
    assert chosen["gate_names"] == [NAME] and chosen["route"][-3:] == list(gate.points), chosen
    assert original["status"] == "ROUTE" and chosen["distance_m"] < original["distance_m"], original
    assert isclose(chosen["distance_m"], gate.meters, abs_tol=1e-7)
    samples = (NODES[0], 480693746, 7631495420, 8766414568, 7841481421, 7628615195)
    pairs = []
    for node in samples:
        for step in (False, True):
            request = query(graph.positions[node], step_free=step)
            before, after = (route_fields(instance.plan(request, now=now)) for instance in (baseline, app))
            if step:
                assert before == after, (node, before, after)
            if after.get("gate_names") == [NAME]:
                assert not step and tuple(after["reviewed_osm_gate"]["ordered_osm_nodes"]) == NODES
                assert isclose(fsum(dist(a, b) for a, b in zip(after["route"], after["route"][1:])),
                               after["distance_m"], abs_tol=1e-7)
                if before.get("distance_m") is not None:
                    assert after["distance_m"] < before["distance_m"]
            pairs.append({"origin": node, "step_free": step, "before": before, "after": after})
    pocket = gate.recess.representative_point()
    for target in ("yard_entry", TARGET, "widener"):
        refusal = app.plan_with_state(query(pocket.coords[0], target=target), state, status, now,
                                      target != "widener")
        assert refusal["status"] == "UNKNOWN_START" and "route" not in refusal

    # Both official source reads above are genuine. This gate closure is injected.
    clock = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    starts, ends = clock + timedelta(minutes=1), clock + timedelta(minutes=3)
    text = (f"Johnston Gate will be closed to pedestrians on {starts:%B %d, %Y} "
            f"from {starts:%I:%M %p} to {ends:%I:%M %p} for maintenance.")
    claims = locally_applicable_claims(text, YARD_SCHEDULE_URL, clock)
    assert len(claims) == 1 and claims[0].key == f"{TARGET}:gate" and claims[0].mode == "foot"
    assert claims[0].start == starts and claims[0].end == ends
    injected = {"id": "johnston-controlled", "url": YARD_SCHEDULE_URL, "status": "FETCHED",
                "hash": sha256(text.encode()).hexdigest(), "claims": claims}
    snapshot, plan = app.snapshot, app.plan
    app.snapshot = lambda: snapshot(clock)
    app.plan = lambda request: plan(request, now=clock)
    output.mkdir(parents=True, exist_ok=False)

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
                    for kind in ("events", "upcoming", "pending_gates"):
                        for event in view.get(kind, ()):
                            if event["key"] == f"{TARGET}:gate":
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
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#identity", "visitor")
                page.select_option("#destination", "yard_entry")
                canvas = page.locator("#campus")
                bounds = canvas.bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                canvas.click(position={"x": bounds["width"] / 2 + (anchor[0] - 325720) * scale,
                                       "y": bounds["height"] / 2 - (anchor[1] - 4693440) * scale})

                def planning(response):
                    return urlsplit(response.url).path == "/walk/plan"

                with page.expect_response(planning) as entry:
                    page.get_by_role("button", name="Start walking directions").click()
                first = entry.value.json()
                assert first["status"] == "ROUTE" and first["gate_names"] == [NAME], first
                page.get_by_text("Johnston Gate · Yard-side path", exact=True).wait_for()
                page.screenshot(path=output / "published_johnston.png")
                with page.expect_response(planning) as update:
                    clock = starts + timedelta(seconds=2)
                    app.accept_refresh((*official, {**injected, "checked_at": clock}))
                second = update.value.json()
                assert second["status"] == "ROUTE" and second["gate_names"] != [NAME], second
                assert second["distance_m"] > first["distance_m"]
                page.get_by_text("Controlled test event", exact=False).wait_for()
                page.screenshot(path=output / "controlled_closed_detour.png")
                direct = app.plan(query(anchor, target=TARGET))
                assert direct["status"] == "GATE_CLOSED" and "route" not in direct
                with page.expect_response(planning) as recovery:
                    clock = ends + timedelta(seconds=2)
                    app.accept_refresh((*official, {**injected, "checked_at": clock}))
                third = recovery.value.json()
                assert third["status"] == "ROUTE" and third["gate_names"] == [NAME], third
                assert third["route"] == first["route"] and third["distance_m"] == first["distance_m"]
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()
    receipt = {"real_official_status": status, "graph_version": graph.version, "gate": gate.public_record(),
               "paired_requests": pairs, "geometry_refusals": 3,
               "browser": {label: route_fields(route) for label, route in
                           (("published", first), ("controlled_close", second), ("controlled_reread", third))},
               "controlled_notice": text, "after_site_access_verified": False}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print("Verified Johnston gate, then controlled reroute and restoration",
          round(first["distance_m"], 3), round(second["distance_m"], 3), round(third["distance_m"], 3))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "frozen_file", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium")
    run(*vars(cli.parse_args()).values())
