"""Test Lamont entrance changes on real campus geometry with controlled notices and hours."""

import argparse
from datetime import datetime
import json
from pathlib import Path
from threading import Thread
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright


NY = ZoneInfo("America/New_York")
DAY = "December 24, 2026"
SOURCE = "https://library.harvard.edu/libraries/lamont/accessibility"
AUTOMATIC = f"Lamont Library's Quincy Street automatic door will be closed on {DAY} from 10:03 AM to 10:05 AM for maintenance."
STANDARD = f"Lamont Library's Quincy Street standard door will be closed on {DAY} from 10:03 AM to 10:05 AM for maintenance."
DIRECTION = "Use the Quincy Street standard door instead."
REOPEN = f"Lamont Library's Quincy Street automatic door will reopen on {DAY} at 10:05 AM after maintenance."
SHARED = f"Lamont Library's Quincy Street sidewalk will be closed on {DAY} from 10:03 AM to 10:05 AM for repairs."


def at(minute, second=0):
    return datetime(2026, 12, 24, 10, minute, second, tzinfo=NY)


def run(campus, output, chromium):
    campus, output = campus.resolve(), output.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation, locally_applicable_claims
    from harvard_terminal_refinement_trial import LAMONT_START
    from harvard_navigation import LAMONT_AUTOMATIC, LAMONT_STANDARD

    def update(walk, moment, notice="", *, source=SOURCE, hours="open"):
        close = at(30) if hours == "open" else at(1)
        calendar = {"id": "D01", "url": SOURCE, "checked_at": moment, "claims": (),
                    "title": "Controlled calendar", "status": "UNAVAILABLE"}
        if hours != "unknown":
            calendar.update(status="FETCHED", calendar=(moment.date(), {"lamont": [(at(0), close)]}))
        message = {"id": "lamont-controlled", "url": source, "checked_at": moment,
                   "status": "FETCHED", "title": "Controlled door notice",
                   "claims": tuple(locally_applicable_claims(notice, source, moment))}
        walk.accept_refresh((calendar, message))
        return message["claims"]

    x, y = LAMONT_START
    query = {"x": x, "y": y, "building": "lamont", "identity": "harvard_id", "step_free": False}
    qualified = AUTOMATIC + " " + DIRECTION
    walk = LiveNavigation(campus_sources=campus)
    update(walk, at(2, 45), qualified)
    forecast = walk.plan(query, now=at(2, 45))
    assert forecast["status"] == "ROUTE" and forecast["door"]["node"] == LAMONT_STANDARD, forecast
    assert forecast["planned_avoidance"][0]["key"] == "lamont:door:automatic"
    assert abs(forecast["distance_m"] - 22.222025537) < .002, forecast
    assert abs(forecast["door_gap_m"] - .98647375) < .001, forecast
    assert forecast["arrival_scope"] == "entrance_approach" and forecast["step_free_unverified"]
    assert not forecast["permission_verified_at_site"]

    def trial(notice, moment=at(3), *, source=SOURCE, hours="open", **options):
        replay = LiveNavigation(campus_sources=campus)
        update(replay, moment, notice, source=source, hours=hours)
        return replay.plan({**query, **options}, now=moment)

    normal = trial("")
    distant = trial(qualified, at(2, 20))
    standard_only = trial(STANDARD)
    assert all(row["status"] == "ROUTE" and row["door"]["node"] == LAMONT_AUTOMATIC
               for row in (normal, distant, standard_only)), (normal, distant, standard_only)
    controls = {
        "no_directive": trial(AUTOMATIC),
        "untrusted_directive": trial(qualified, source="https://example.test/notice"),
        "directives_without_qualified_window": trial(AUTOMATIC.replace("10:05 AM", "10:01 AM") + " " + DIRECTION),
        "vague_entrance": trial(qualified.replace("Quincy Street automatic door", "Quincy Street entrance")),
        "ordinary_id_required": trial(qualified, identity="visitor"),
        "step_free_required": trial(qualified, step_free=True),
        "both_doors": trial(qualified + "\n" + STANDARD),
        "shared_walkway": trial(qualified + "\n" + SHARED),
        "shared_ramp": trial(qualified + "\n" + SHARED.replace("sidewalk", "ramp")),
        "shared_walkway_at_arrival": trial(qualified + "\n" + SHARED, at(2, 45)),
        "uncertain_standard_door": trial(qualified + "\nLamont Library's Quincy Street standard door is closed for repairs."),
        "closed_library": trial(qualified, hours="closed"),
        "unknown_hours": trial(qualified, hours="unknown"),
        "direction_expires_before_arrival": trial(qualified, at(4, 50)),
    }
    assert all(row["status"] != "ROUTE" and "route" not in row for row in controls.values()), {
        key: row["status"] for key, row in controls.items()
    }
    assert not walk.nav.door_closure_arcs(LAMONT_AUTOMATIC) and not walk.nav.door_closure_arcs(LAMONT_STANDARD)
    start = walk.surveyed.bind_local(x, y)
    assert start is not None
    standard_node, _ = walk.surveyed.safe_approaches[LAMONT_STANDARD]
    auto_node, _ = walk.surveyed.safe_approaches[LAMONT_AUTOMATIC]
    assert walk.surveyed.campus_path(start, standard_node, frozenset({30, 31}), None, step_free=False)
    assert all(walk.surveyed.campus_path(start, target, frozenset({24, 25}), None, step_free=False) is None
               for target in (standard_node, auto_node))

    instant = at(2, 40)
    walk = LiveNavigation(campus_sources=campus)
    snapshot, plan = walk.snapshot, walk.plan
    walk.snapshot = lambda: snapshot(instant)
    walk.plan = lambda data: plan(data, now=instant)
    update(walk, instant)

    class ReplayHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *_):
            pass

    output.mkdir(parents=True, exist_ok=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "lamont")
                page.select_option("#identity", "harvard_id")
                page.uncheck("#step-free")
                page.evaluate("""() => {
                    const tag = document.createElement('aside');
                    tag.textContent = 'CONTROLLED DOOR NOTICE · Real campus map · Controlled hours';
                    tag.style.cssText = 'position:fixed;bottom:8px;right:10px;background:#152335;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                    document.body.append(tag);
                }""")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                scale = min(box["width"] / 438, box["height"] / 375)
                canvas.click(position={"x": box["width"] / 2 + (x - 325720) * scale,
                                       "y": box["height"] / 2 - (y - 4693440) * scale})

                def photo():
                    wide = page.locator('#arrival > img[src$="lamont-quincy-facade.jpg"]')
                    wide.wait_for()
                    assert wide.evaluate("img => img.decode().then(() => img.naturalWidth)") == 960
                    assert page.get_by_text("2012 close-up of the Quincy Street entrance", exact=True).is_visible()

                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                before = response.value.json()
                assert before["status"] == "ROUTE" and before["door"]["node"] == LAMONT_AUTOMATIC, before
                photo()
                page.screenshot(path=output / "01_automatic.png")

                with page.expect_response("**/walk/plan") as response:
                    instant = at(3)
                    claims = update(walk, instant, qualified)
                alternate = response.value.json()
                assert alternate["status"] == "ROUTE" and alternate["door"]["node"] == LAMONT_STANDARD, alternate
                assert alternate["arrival_scope"] == "entrance_approach" and alternate["door_gap_m"] > 0.98
                assert alternate["door"]["photo_scope"] == "facade_reference"
                page.locator("#route-summary").get_by_text("Maintenance", exact=False).wait_for()
                photo()
                page.screenshot(path=output / "02_standard_approach.png")

                with page.expect_response("**/walk/plan") as response:
                    page.check("#step-free")
                no_step_free = response.value.json()
                assert no_step_free["status"] == "ENTRANCE_UNAVAILABLE" and "route" not in no_step_free
                page.locator("#entrance-options summary").click()
                page.get_by_text("Step-free use unverified", exact=True).first.wait_for()
                page.screenshot(path=output / "03_step_free_refusal.png")

                with page.expect_response("**/walk/plan") as response:
                    instant = at(5, 1)
                    update(walk, instant, REOPEN)
                restored = response.value.json()
                assert restored["status"] == "ROUTE" and restored["door"]["node"] == LAMONT_AUTOMATIC, restored
                assert restored["route"] == before["route"]
                photo()
                page.screenshot(path=output / "04_automatic_restored.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    def minimized(row):
        keys = ("status", "route", "distance_m", "door", "door_gap_m", "arrival_scope",
                "arrival_estimate_local", "revalidate_at", "reason", "events", "planned_avoidance", "campus_arc_ids")
        return {key: row[key] for key in keys if key in row}

    receipt = {
        "evidence_scope": "controlled door notices and calendar on real campus geometry",
        "source_url_namespace": SOURCE,
        "field_access_verified": False,
        "raw_controlled_notices": [qualified, STANDARD, REOPEN, SHARED],
        "parsed_actions": [claim.action for claim in claims],
        "graph_version": walk.nav.graph.version,
        "browser": {label: minimized(row) for label, row in {
            "automatic": before, "alternate": alternate, "step_free": no_step_free, "restored": restored
        }.items()},
        "forecast": minimized(forecast),
        "controls": {name: minimized(row) for name, row in {
            **controls, "no_notice": normal, "closure_after_arrival": distant, "standard_only": standard_only
        }.items()},
        "graph_controls": {"automatic_tail_mask": [30, 31], "shared_approach_mask": [24, 25]},
    }
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Browser doors:", before["door"]["node"], alternate["door"]["node"], no_step_free["status"],
          restored["door"]["node"])
    print("Geometry:", round(before["distance_m"], 3), round(alternate["distance_m"], 3),
          "m; standard exterior gap", round(alternate["door_gap_m"], 3), "m")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium", required=True)
    run(**vars(cli.parse_args()))
