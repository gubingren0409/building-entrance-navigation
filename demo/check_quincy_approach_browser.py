"""Check dynamic Quincy directions in the real local browser, using labeled controls."""

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(evidence, output, chromium, campus=None):
    from start import Handler, ThreadingHTTPServer
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notices import NY
    from harvard_quincy_approach import NORTH_WEST, WEST_SIDE, EAST_SIDE
    from harvard_reviewed_footway import ReviewedClosure, ScopedFootwayMask

    patch = evidence / "stage76_quincy_connection/reviewed_quincy_approach.json"
    live = current_navigation(evidence, quincy_approach=patch, campus=campus)
    legacy = current_navigation(evidence, campus=campus)
    graph = live.nav.graph
    assert graph.arcs[:len(legacy.nav.graph.arcs)] == legacy.nav.graph.arcs
    assert len(graph.quincy_arcs) == 100
    x, y = graph.positions[NORTH_WEST]
    t0 = datetime(2026, 12, 26, 12, tzinfo=NY)
    clock = t0
    period = [(t0 - timedelta(hours=1), t0 + timedelta(hours=2))]

    def calendar(moment, open_calendar=True):
        return {"id": "D01", "status": "FETCHED", "checked_at": moment, "claims": (),
                "title": "Controlled Houghton calendar",
                "calendar": (moment.date(), {"houghton": period if open_calendar else []})}

    query = dict(x=x, y=y, identity="visitor", step_free=False, building="houghton")
    legacy.rows = (calendar(t0),)
    legacy_result = legacy.plan(query, now=t0)
    assert legacy_result["status"] == "UNKNOWN_START", legacy_result["status"]
    snapshot, plan = live.snapshot, live.plan
    live.snapshot = lambda: snapshot(clock)
    live.plan = lambda data: plan(data, now=clock)
    live.reviewed_replay = True

    class LocalHandler(Handler):
        def walking(self):
            return live

        def do_GET(self):
            if urlsplit(self.path).path == "/walk/controlled-event":
                return self.send(fixture)
            return super().do_GET()

        def log_message(self, *_):
            pass

    fixture = {"provenance": "controlled", "reason": "Controlled west-side sidewalk closure",
               "open_library_is_a_control": True,
               "historical_notice_does_not_identify_the_closed_side": True}
    fixture_raw = json.dumps(fixture, indent=2).encode()
    output.mkdir(parents=True, exist_ok=False)
    (output / "controlled_event.json").write_bytes(fixture_raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        source = url + "/walk/controlled-event"
        affected = frozenset(graph.by_way[WEST_SIDE]) & graph.quincy_arcs
        east = frozenset(graph.by_way[EAST_SIDE]) & graph.quincy_arcs
        assert affected and east and affected.isdisjoint(east)

        def closure(moment, arcs, key="west"):
            mask = ScopedFootwayMask("controlled:" + key, graph.version, moment,
                                     moment + timedelta(minutes=1), arcs)
            return ReviewedClosure(mask, source, "Quincy Street pedestrian approach", fixture["reason"],
                                   moment, moment, "controlled", sha256(fixture_raw).hexdigest(),
                                   "Controlled closure timing and sidewalk side.")

        def update(moment, closures=(), open_calendar=True):
            nonlocal clock
            live.rows = (calendar(moment, open_calendar),)
            live.reviewed_footway = closures
            clock = moment

        update(t0)
        before_exact = plan(query, now=t0)
        assert before_exact["status"] == "ROUTE", (before_exact["status"], before_exact.get("reason"))
        t1 = t0 + timedelta(minutes=1)
        update(t1, (closure(t1, affected),))
        during_exact = plan(query, now=t1)
        assert during_exact["status"] == "ROUTE", (during_exact["status"], during_exact.get("reason"))
        assert affected.intersection(before_exact["native_arc_ids"])
        assert not affected.intersection(during_exact["native_arc_ids"])
        assert east.intersection(during_exact["native_arc_ids"])
        assert abs(during_exact["distance_m"] - before_exact["distance_m"] - 8.835) < 0.01
        update(t1, (closure(t1, east, "east"),))
        east_only = plan(query, now=t1)
        assert east_only["native_arc_ids"] == before_exact["native_arc_ids"]
        update(t1, (closure(t1, affected), closure(t1, east, "east")))
        both = plan(query, now=t1)
        assert both["status"] != "ROUTE" and "route" not in both
        update(t1 + timedelta(minutes=1), open_calendar=False)
        closed = plan(query, now=clock)
        assert closed["status"] == "BUILDING_CLOSED" and "route" not in closed
        update(t0)
        step_free = plan(dict(query, step_free=True), now=t0)
        assert step_free["status"] != "ROUTE" and "unverified" in step_free["reason"], (
            step_free["status"], step_free.get("reason"), step_free.get("native_arc_ids"))

        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url + "/walk", wait_until="domcontentloaded")
                page.locator("#quincy-map").click()
                page.select_option("#destination", "houghton")
                page.select_option("#identity", "visitor")
                page.uncheck("#step-free")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                xs, ys = zip(*graph.quincy_focus)
                mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
                scale = min(box["width"] / (max(xs) - min(xs) + 120), box["height"] / (max(ys) - min(ys) + 120))
                canvas.click(position={"x": box["width"] / 2 + (x - mx) * scale,
                                       "y": box["height"] / 2 - (y - my) * scale})
                page.evaluate("""() => {
                    const label = document.createElement('aside');
                    label.textContent = 'CONTROLLED QUINCY TEST · closure and library hours are experimental settings';
                    label.style.cssText = 'position:fixed;bottom:10px;right:12px;color:white;background:#15344a;'
                        + 'font:600 13px system-ui;padding:8px 12px;border-radius:5px;z-index:9999';
                    document.body.append(label);
                }""")

                def loaded(name):
                    page.wait_for_function("""() => [...document.querySelectorAll('#arrival img')]
                        .some(img => img.src.endsWith('houghton-east-main.jpg') && img.naturalWidth > 0)""")
                    page.screenshot(path=output / name)

                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                before = response.value.json()
                assert before["status"] == "ROUTE", (before["status"], before.get("reason"))
                loaded("quincy_before.png")
                with page.expect_response("**/walk/plan", timeout=16000) as response:
                    update(t1, (closure(t1, affected),))
                during = response.value.json()
                page.get_by_text(fixture["reason"], exact=False).first.wait_for()
                loaded("quincy_detour.png")
                with page.expect_response("**/walk/plan", timeout=16000) as response:
                    update(t1 + timedelta(minutes=1), (closure(t1, affected),))
                restored = response.value.json()
                loaded("quincy_restored.png")
                assert all(row["status"] == "ROUTE" and row["door"]["node"] == 1736 and row["quincy_approach"]
                           for row in (before, during, restored))
                assert before["native_arc_ids"] == restored["native_arc_ids"]
                assert affected.intersection(before["native_arc_ids"])
                assert affected.isdisjoint(during["native_arc_ids"])
                assert any("Solomon" in name for name in during["gate_names"])
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    results = {"injected_inputs": fixture, "baseline_without_extension": legacy_result["status"],
               "exact_map_node": {"before": before_exact, "during": during_exact, "only_east": east_only,
                                  "both": both, "closed_calendar": closed, "step_free": step_free},
               "browser": {"before": before, "during": during, "restored": restored},
               "blocked_west_arc_ids": sorted(affected), "blocked_east_arc_ids": sorted(east),
               "saw_loaded_houghton_door_photo": True}
    (output / "receipt.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Quincy browser distances:", before["distance_m"], during["distance_m"], restored["distance_m"])
    print("Quincy controls:", both["status"], closed["status"], step_free["status"])


if __name__ == "__main__":
    argument = argparse.ArgumentParser(description=__doc__)
    argument.add_argument("--evidence", type=Path, required=True)
    argument.add_argument("--output", type=Path, required=True)
    argument.add_argument("--chromium", required=True)
    argument.add_argument("--campus", type=Path, help="Restored campus-geometry directory after extracting the package")
    options = argument.parse_args()
    run(options.evidence.resolve(), options.output.resolve(), options.chromium,
        options.campus.resolve() if options.campus else None)
