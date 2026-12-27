"""Verify real publisher reads and a controlled Yard disagreement in Chromium."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def verify(evidence, baseline, snapshot, output, chromium):
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LAMONT_HISTORY_ID, LAMONT_HISTORY_URL, LiveNavigation, check_source
    from harvard_notices import NY
    from harvard_public_yard import VISITOR_SOURCE_ID, VISITOR_URL
    from harvard_sources import PageText
    from harvard_yard_publisher import YARD_SCHEDULE_ID, YARD_SCHEDULE_URL, parse_yard_gate_window

    output.mkdir(parents=True, exist_ok=False)
    spec = spec_from_file_location("stage60_frozen", baseline)
    frozen = module_from_spec(spec)
    sys.modules[spec.name] = frozen
    spec.loader.exec_module(frozen)
    yard = {"id": YARD_SCHEDULE_ID, "url": YARD_SCHEDULE_URL}
    police = {"id": LAMONT_HISTORY_ID, "url": LAMONT_HISTORY_URL}
    hours = {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/"}
    visit = {"id": VISITOR_SOURCE_ID, "url": VISITOR_URL}
    with ThreadPoolExecutor(max_workers=4) as pool:
        real_yard, real_police, real_hours, real_visit = list(pool.map(check_source, (yard, police, hours, visit)))
        before_yard, before_police = list(pool.map(frozen.check_source, (yard, police)))
    availability = [{key: row.get(key) for key in ("id", "status", "checked_at", "hash", "retrieval_method", "error")}
                    for row in (real_yard, real_police, real_hours, real_visit, before_yard, before_police)]
    (output / "source_checks.json").write_text(json.dumps(availability, indent=2, default=str), encoding="utf-8")
    assert all(row["status"] == "FETCHED" for row in (real_yard, real_police, real_hours, real_visit)), availability
    assert real_yard["yard_gate_window"]["gates"] == [
        "johnston", "meyer (thayer)", "sever", "solomon", "wadsworth", "widener",
    ]
    assert real_police["lamont_history"]["reopened_at"] == "2026-12-09T15:15:00-05:00"
    assert real_police["lamont_history"]["published_at"] == "2026-12-09T16:10:00-05:00"
    assert real_police["lamont_history"]["evacuation_start"] is None and not real_police["claims"]

    sources = (real_hours, real_visit, real_police)
    options = {
        "crosswalk_network": evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        "campus_sources": evidence / "official_access_extended",
        "jfk_network": evidence / "jfk_connector/reviewed_jfk_final.json",
        "yard_connector": evidence / "yard_connection_independent/verified_walking_connector_internal.json",
        "jfk_detour": evidence / "jfk_permit_detour/reviewed_detour_links.json",
        "jfk_eliot_crossing": evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        "east_river": evidence / "stage55_east_river/reviewed_east_river.json",
    }
    old = frozen.LiveNavigation(**options, notice_state_path=output / "baseline.sqlite")
    db = output / "candidate.sqlite"
    app = LiveNavigation(**options, notice_state_path=db)
    old.accept_refresh((real_hours, real_visit, before_yard, before_police))
    app.accept_refresh((*sources, real_yard))
    original = app
    graph = app.nav.graph

    def brief(result):
        return {key: result.get(key) for key in (
            "status", "building", "distance_m", "door", "gate_names", "native_arc_ids", "arc_ids",
            "route", "reason", "events", "gate_selection",
        )}

    x, y = graph.positions[8766414568]
    queries = [dict(x=x, y=y, building=target, identity=identity) for target, identity in (
        ("yard_entry", "visitor"), ("morgan_gate", "visitor"), ("lamont", "harvard_id"),
    )]
    verified = [{"before": brief(old.plan(query)), "after": brief(app.plan(query))} for query in queries]
    assert all(row["before"] == row["after"] for row in verified), verified
    assert verified[0]["after"]["status"] == "ROUTE"
    assert verified[2]["after"]["status"] == "BUILDING_CLOSED"
    initial_status = app.snapshot()[1]
    assert initial_status["yard_access"]["gate_source_check"]["status"] == "PUBLISHED_GATES_MATCH"
    assert not initial_status["events"]
    assert initial_status["lamont_access_history"] == real_police["lamont_history"]

    content = snapshot.read_bytes()
    needle = b"Solomon, Sever, Wadsworth"
    replaced = content.replace(needle, b"Solomon, Dexter, Wadsworth", 1)
    assert content != replaced
    parser = PageText()
    parser.feed(replaced.decode("utf8"))
    disagreement = parse_yard_gate_window(parser.text())
    assert disagreement and "dexter" in disagreement["gates"] and "sever" not in disagreement["gates"]

    def unbound():
        return {**yard, "checked_at": datetime.now(NY), "status": "UNAVAILABLE"}

    class BrowserHandler(Handler):
        def walking(self):
            return app

        def log_message(self, *_):
            pass

    browser_result = {}
    with ThreadingHTTPServer(("127.0.0.1", 0), BrowserHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as client:
                browser = client.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1450, "height": 950}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.get_by_text("Official source checks", exact=True).click()
                page.get_by_text("The current Harvard gate bulletin matched", exact=False).wait_for()
                page.select_option("#destination", "yard_entry")
                page.select_option("#identity", "visitor")
                page.locator("#eliot-house-advisory summary").click()
                page.get_by_role("button", name="Choose a river-side start").click()
                page.locator("#campus").press("Enter")

                def plan_post(response):
                    return urlsplit(response.url).path == "/walk/plan"

                with page.expect_response(plan_post) as received:
                    page.get_by_role("button", name="Start walking directions").click()
                opened = received.value.json()
                assert opened["status"] == "ROUTE", opened
                page.locator("#walking-steps").wait_for()
                browser_result["real_gate"] = brief(opened)
                page.screenshot(path=output / "real_gate_route.png")

                with page.expect_response(plan_post) as refused:
                    changed = {**real_yard, "checked_at": datetime.now(NY), "hash": sha256(replaced).hexdigest(),
                               "yard_gate_window": disagreement}
                    app.accept_refresh((*sources, changed))
                mismatch = refused.value.json()
                assert mismatch["status"] == "GATE_ACCESS_UNCERTAIN", mismatch
                assert "latest Harvard Yard gate notice needs review" in mismatch["reason"]
                assert not mismatch.get("route")
                page.get_by_text("Check Yard access", exact=True).wait_for()
                assert not page.locator("#walking-steps").is_visible()
                browser_result["controlled_disagreement"] = brief(mismatch)

                app.accept_refresh((*sources, unbound()))
                assert app.snapshot()[1]["yard_access"]["gate_source_check"]["status"] == "REVIEW_REQUIRED"
                assert app.plan(queries[0])["status"] == "GATE_ACCESS_UNCERTAIN"
                app = LiveNavigation(**options, notice_state_path=db)
                app.accept_refresh((*sources, unbound()))
                assert app.snapshot()[1]["yard_access"]["gate_source_check"]["status"] == "REVIEW_REQUIRED"
                assert app.plan(queries[1])["status"] == "GATE_ACCESS_UNCERTAIN"
                browser_result["held_after_restart"] = brief(app.plan(queries[0]))

                with page.expect_response(plan_post, timeout=20000) as restored:
                    # The HTTP client starts its own Playwright loop.
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        fresh = pool.submit(check_source, yard).result()
                    (output / "source_reread.json").write_text(
                        json.dumps(fresh, indent=2, default=str), encoding="utf-8"
                    )
                    assert fresh["status"] == "FETCHED" and fresh["yard_gate_window"] == real_yard["yard_gate_window"], fresh
                    app.accept_refresh((*sources, fresh))
                restored_route = restored.value.json()
                assert brief(restored_route) == brief(opened), restored_route
                browser_result["real_gate_reread"] = brief(restored_route)

                with page.expect_response(plan_post) as lamont:
                    page.select_option("#identity", "harvard_id")
                assert lamont.value.ok
                with page.expect_response(plan_post) as lamont:
                    page.select_option("#destination", "lamont")
                assert lamont.value.json()["status"] == "BUILDING_CLOSED"
                page.get_by_text("Library closed", exact=True).wait_for()
                if not page.locator("#sources").is_visible():
                    page.get_by_text("Official source checks", exact=True).click()
                page.get_by_text("Historical report. Lamont reopened", exact=False).wait_for()
                page.set_viewport_size({"width": 1450, "height": 1450})
                page.screenshot(path=output / "lamont_history_and_calendar.png")
                page.locator("#source-box").screenshot(path=output / "official_source_card.png")
                browser_result["real_lamont"] = brief(lamont.value.json())
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()
            for instance in (old, original, app):
                instance.notice_state.close()
    receipt = {
        "same_live_route_and_refusal": verified, "initial_real_status": initial_status, "browser": browser_result,
        "previous_client": [before_yard, before_police], "public_reads": [real_yard, real_police, fresh],
        "controlled_gate_change": disagreement, "controlled_gate_document_sha256": sha256(replaced).hexdigest(),
        "scope": "historical Lamont police report, published Yard schedule, controlled disagreement/outage and restart",
    }
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, default=str), encoding="utf-8")
    print("Verified live Yard bulletin, historical Lamont reopening and controlled policy disagreement recovery.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "baseline", "snapshot", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium")
    verify(*vars(parser.parse_args()).values())
