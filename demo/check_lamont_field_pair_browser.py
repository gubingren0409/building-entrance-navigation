"""Replay the evidenced Lamont building restriction with controlled delivery and hours."""

import argparse
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(campus, evidence, output, chromium):
    campus, evidence, output = (p.resolve() for p in (campus, evidence, output))
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LAMONT_HISTORY_ID, LAMONT_HISTORY_URL, LiveNavigation
    from harvard_notices import Claim
    from harvard_terminal_refinement_trial import LAMONT_START

    evidence_bytes = (evidence / "stage70_lamont_field_pair/evidence.json").read_bytes()
    case = json.loads(evidence_bytes)
    source_file = evidence / "stage60_live_sources/browser_verified/receipt.json"
    source_bytes = source_file.read_bytes()
    history = json.loads(source_bytes)["initial_real_status"]["lamont_access_history"]
    timing = case["replay"]
    observed = case["observations"]

    def time(values, key):
        return datetime.fromisoformat(values[key])

    initial = time(timing, "initial_query_local")
    delivered = time(timing, "closure_delivery_local")
    resumed = time(observed, "hupd_reported_library_reopening_local")
    issued = time(observed, "hupd_warning_issued_local")
    released = time(timing, "normalised_reopening_delivery_local")
    assert history["reopened_at"] == resumed.isoformat() and history["published_at"] == issued.isoformat()
    assert history["evacuation_start"] is None and history["source"] == LAMONT_HISTORY_URL
    assert delivered < resumed < issued <= released

    clock = initial
    walk = LiveNavigation(campus_sources=campus)
    snapshot, plan = walk.snapshot, walk.plan
    walk.snapshot = lambda: snapshot(clock)
    walk.plan = lambda data: plan(data, now=clock)

    class ReplayHandler(Handler):
        def walking(self):
            return walk

        def do_GET(self):
            if urlsplit(self.path).path == "/walk/replay-evidence":
                return self.send(case)
            return super().do_GET()

        def send(self, body, mime="application/json", code=200):
            if isinstance(body, dict):
                for view in (body, body.get("source_status", {})):
                    for row in view.get("events", ()):
                        if row["source"] == replay_source:
                            row["provenance"] = "historical_replay"
                            row["window_note"] = "Closure observed around 1:10 PM Eastern. Replay received it at 2:00 PM."
            return super().send(body, mime, code)

        def log_message(self, *_):
            pass

    output.mkdir(parents=True, exist_ok=False)
    x, y = LAMONT_START
    query = {"x": x, "y": y, "building": "lamont", "identity": "harvard_id", "step_free": True}

    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        local_url = f"http://127.0.0.1:{server.server_port}"
        replay_source = local_url + "/walk/replay-evidence"
        reason = "Emergency evacuation"
        closure = Claim("lamont:building", "EVACUATE", "lamont", "building", "foot", "reconstructed",
                        delivered, None, "observation", reason, None, (), replay_source, delivered, None, 0, 0)
        reopening = replace(closure, action="REOPEN", start=resumed, precision="minute",
                            observed_at=released, published_at=issued)
        calendar_window = [(time(timing, "calendar_open_local"), time(timing, "calendar_close_local"))]

        def update(moment, *records, calendar=True):
            nonlocal clock
            row = {"id": "D01", "url": replay_source, "checked_at": moment, "claims": (),
                   "title": "Controlled replay calendar", "status": "UNAVAILABLE"}
            if calendar:
                row.update(status="FETCHED", calendar=(moment.date(), {"lamont": calendar_window}))
            walk.accept_refresh((row, *records))
            clock = moment

        def replay_record(claim, source_id="lamont-field-replay"):
            return {"id": source_id, "url": replay_source, "checked_at": claim.observed_at,
                    "status": "FETCHED", "claims": (claim,)}

        def check_cutoff(at, *records):
            update(at, *records)
            state, _ = snapshot(at)
            row = plan(query, now=at)
            assert row["status"] == "BUILDING_CLOSED" and "route" not in row, row
            assert state.closed_buildings == {"lamont"} and not state.closed_arcs and not state.closed_doors
            return row

        update(initial)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(local_url + "/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "lamont")
                page.select_option("#identity", "harvard_id")
                page.check("#step-free")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                factor = min(box["width"] / 438, box["height"] / 375)
                canvas.click(position={"x": box["width"] / 2 + (x - 325720) * factor,
                                       "y": box["height"] / 2 - (y - 4693440) * factor})
                page.evaluate("""() => {
                    const tag = document.createElement('aside');
                    tag.textContent = 'RETROSPECTIVE EVIDENCE REPLAY · Dec 9, 2026 · controlled hours and delivery';
                    tag.style.cssText = 'position:fixed;bottom:8px;right:10px;background:#152335;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                    document.body.append(tag);
                }""")

                def wait_photo():
                    page.wait_for_function("[...document.querySelectorAll('#arrival img')].some(img => img.naturalWidth > 0)")

                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                before = response.value.json()
                assert before["status"] == "ROUTE" and before["door"]["node"] == 1735, before
                assert before["arrival_scope"] == "entrance_approach"
                wait_photo()
                with page.expect_response("**/walk/plan") as response:
                    update(delivered, replay_record(closure))
                during = response.value.json()
                assert during["status"] == "BUILDING_CLOSED" and "route" not in during, during
                page.locator("#route-summary").get_by_text("Emergency evacuation", exact=False).wait_for()
                page.screenshot(path=output / "lamont_retro_closure.png")

                street_at = time(timing, "street_control_query_local")
                street_reopened = time(observed, "secondary_report_street_alert_local")
                roadway_notice = replace(reopening, key="quincy_street:roadway", target="quincy_street",
                                         scope="road", mode="motor_vehicle", start=street_reopened,
                                         published_at=street_reopened, observed_at=street_at)
                street_control = check_cutoff(street_at, replay_record(roadway_notice, "quincy-roadway-replay"))
                pre_release = check_cutoff(time(timing, "pre_recheck_query_local"))
                history_row = {"id": LAMONT_HISTORY_ID, "url": LAMONT_HISTORY_URL, "status": "FETCHED",
                               "checked_at": issued, "claims": (), "lamont_history": history}
                update(issued, history_row)
                report_only = plan(query, now=issued)
                assert report_only["status"] == "BUILDING_CLOSED" and "route" not in report_only
                assert report_only["source_status"]["lamont_access_history"] == history

                with page.expect_response("**/walk/plan") as response:
                    update(released, history_row, replay_record(reopening))
                after = response.value.json()
                assert after["status"] == "ROUTE" and after["door"] == before["door"], after
                assert after["route"] == before["route"] and after["distance_m"] == before["distance_m"]
                wait_photo()
                page.locator("#source-box summary").click()
                page.locator("#sources").get_by_text("Historical report. Lamont reopened", exact=False).wait_for()
                page.screenshot(path=output / "lamont_retro_reopened.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

        update(released, history_row, calendar=False)
        no_calendar = plan(query, now=clock)
        assert no_calendar["status"] == "SCHEDULE_UNAVAILABLE" and "route" not in no_calendar
        update(time(timing, "calendar_control_query_local"), history_row)
        after_hours = plan(query, now=clock)
        assert after_hours["status"] == "BUILDING_CLOSED" and "route" not in after_hours
        confirmed, _ = snapshot()
        assert not confirmed.closed_arcs and not confirmed.closed_doors

    def fields(route):
        keys = ("status", "route", "door", "door_gap_m", "arrival_scope", "distance_m", "reason", "events")
        return {key: route[key] for key in keys if key in route}

    receipt = {"evidence_sha256": sha256(evidence_bytes).hexdigest(),
               "original_hupd_receipt_sha256": sha256(source_bytes).hexdigest(),
               "query_times_and_assumptions": timing, "photo_loaded_after_replay": True,
               "graph_version": walk.nav.graph.version, "quincy_pedestrian_extent_verified": False,
               "closed_street_arcs_added_by_case": 0,
               "roadway_control_input": {"observed_at": street_at.isoformat(), "effective_at": street_reopened.isoformat(),
                                         "key": roadway_notice.key, "scope": roadway_notice.scope,
                                         "mode": roadway_notice.mode, "is_retrospective_normalisation": True},
               "browser": {"before": fields(before), "during": fields(during), "after": fields(after)},
               "controls": {"reported_street_reopening": fields(street_control), "physical_reopened_no_release": fields(pre_release),
                            "history_display_only": fields(report_only), "unknown_calendar": fields(no_calendar),
                            "closed_calendar": fields(after_hours)}}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Lamont historical replay:", before["status"], during["status"], after["status"],
          "same entrance approach metres", round(after["distance_m"], 3))
    print("Controls:", *(row["status"] for row in (street_control, pre_release, report_only, no_calendar, after_hours)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "evidence", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium", required=True)
    run(**vars(cli.parse_args()))
