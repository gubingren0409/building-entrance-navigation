"""Verify that actual Widener archive bytes affect only a historical replay."""

import argparse
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright


def run(campus, evidence, output, chromium):
    campus, evidence, output = (path.resolve() for path in (campus, evidence, output))
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation, check_source, locally_applicable_claims
    from harvard_navigation import WIDENER_MAIN
    from harvard_notice_state import NoticeState, decode_claim
    from harvard_notices import NY, extract
    from harvard_sources import PageText
    from harvard_surveyed_approach import WIDENER_DOOR

    def at(year, month, day):
        return datetime(year, month, day, 12, tzinfo=NY)

    output.mkdir(parents=True, exist_ok=False)
    archive = {}
    raw_rows = {}
    verified_bytes = []
    frozen = json.loads((evidence / "frozen_claims.json").read_bytes())
    present = at(2026, 12, 26)
    for receipt in json.loads((evidence / "capture.json").read_bytes()):
        key = receipt["id"]
        if key not in {"E02", "E03"}:
            continue
        source = receipt["url"]
        assert receipt["status"] == "FETCHED" and frozen[key]["capture_sha256"] == receipt["sha256"]
        archived = tuple(replace(decode_claim(claim, source), observed_at=present) for claim in frozen[key]["claims"])
        raw = archived
        path = evidence / f"{key}.html"
        if path.is_file():
            body = path.read_bytes()
            assert sha256(body).hexdigest() == receipt["sha256"]
            reader = PageText()
            reader.feed(body.decode(receipt["charset"]))
            reader.close()
            text = reader.text()
            raw = tuple(extract(text, source, observed_at=present))
            assert raw == archived
            verified_bytes.append(key)
            with patch("harvard_live.fetch_source_html", return_value=(body, receipt["charset"], "archive_bytes")):
                inspected = check_source({"id": key, "url": source})
            assert inspected["status"] == "FETCHED" and inspected["claims"] == []
            assert not locally_applicable_claims(text, source.rstrip("/") + "?ref=copy", present)
        action = "CLOSE" if key == "E02" else "REOPEN"
        (claim,) = [claim for claim in raw if claim.key == "widener:door:main"
                    and claim.action == action and claim.precision == "day"]
        assert claim.published_at and claim.mode == "foot" and claim.reason == "Entrance renovation"
        archive[key] = claim
        raw_rows[key] = {"id": key, "url": source, "checked_at": present, "status": "FETCHED", "claims": raw}

    assert archive["E02"].start.date().isoformat() == "2002-10-19"
    assert archive["E03"].start.date().isoformat() == "2003-04-14"

    def calendar(moment):
        return {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "checked_at": moment,
                "claims": (), "status": "FETCHED", "calendar": (moment.date(), {
                    "widener": [(moment - timedelta(hours=1), moment + timedelta(hours=1))]})}

    def row_fields(result):
        fields = ("status", "door", "distance_m", "route", "arrival_scope", "door_gap_m", "events",
                  "permission_verified_at_site", "arc_ids", "native_arc_ids")
        return {name: result[name] for name in fields if name in result}

    live = LiveNavigation(campus_sources=campus)
    assert not {row["id"] for row in live.sources}.intersection(archive)
    assert any(row["id"] == "LAMONT_ACCESS" for row in live.sources)
    x, y = live.surveyed.graph.positions[live.surveyed.morgan_threshold]
    query = {"x": x, "y": y, "identity": "harvard_id", "step_free": False, "building": "widener"}
    live.accept_refresh((calendar(present),))
    reference = live.plan(query, now=present)
    assert reference["status"] == "ROUTE" and reference["door"]["node"] == WIDENER_MAIN
    results = {"without_archives": row_fields(reference)}
    revision = reference["source_status"]["route_revisions"]["widener"]
    for label, rows in {
        "closure_only": (raw_rows["E02"],),
        "reopen_source_unavailable": (raw_rows["E02"], {**raw_rows["E03"], "status": "UNAVAILABLE", "claims": ()}),
        "both_archives": tuple(raw_rows.values()),
    }.items():
        live.accept_refresh((calendar(present), *rows))
        result = live.plan(query, now=present)
        assert row_fields(result) == row_fields(reference), (label, result)
        assert result["source_status"]["route_revisions"]["widener"] == revision
        results[label] = row_fields(result)

    db = output / "legacy_seed.sqlite3"
    legacy = NoticeState(db)
    legacy.initialize()
    legacy.merge(lambda _rows, _releases: ((), {"E02": raw_rows["E02"]}, {}))
    legacy.close()
    restored_live = LiveNavigation(campus_sources=campus, notice_state_path=db)
    try:
        recovered, _ = restored_live.notice_state.read_latest()
        assert recovered["E02"]["claims"]
        restored_live.rows = (calendar(present),)
        result = restored_live.plan(query, now=present)
        assert row_fields(result) == row_fields(reference), result
        assert result["source_status"]["route_revisions"]["widener"] == revision
        results["legacy_snapshot_after_restart"] = row_fields(result)
    finally:
        restored_live.notice_state.close()

    later = present + timedelta(minutes=1)
    url = "https://library.harvard.edu/libraries/widener/about/accessibility"
    current_notice = "Widener Library's main entrance will close on December 26, 2026 for renovations."
    modern = {"id": "widener-controlled-current", "url": url, "status": "FETCHED", "checked_at": later,
              "claims": locally_applicable_claims(current_notice, url, later)}
    live.accept_refresh((calendar(later), modern, raw_rows["E03"]))
    result = live.plan(query, now=later)
    assert result["status"] == "ROUTE" and result["door"]["node"] == WIDENER_DOOR, result
    assert result["arrival_scope"] == "entrance_approach" and 0.7 < result["door_gap_m"] < 0.8
    results["controlled_current_door_closure"] = row_fields(result)
    release_at = later + timedelta(minutes=1)
    release_url = "https://library.harvard.edu/libraries/widener"
    (closing,) = modern["claims"]
    release = replace(closing, action="REOPEN", start=release_at, observed_at=release_at, source=release_url)
    live.accept_refresh((calendar(release_at), modern, {
        "id": "widener-controlled-release", "url": release_url, "status": "FETCHED", "checked_at": release_at,
        "claims": (release,),
    }))
    result = live.plan(query, now=release_at)
    assert row_fields(result) == row_fields(reference), result
    results["controlled_current_cross_url_release"] = row_fields(result)

    # Only this localhost fixture delivers historical claims to a route engine.
    replay = LiveNavigation(campus_sources=campus)
    clock = at(2002, 10, 18)
    snapshot, plan = replay.snapshot, replay.plan
    replay.snapshot = lambda: snapshot(clock)
    replay.plan = lambda data: plan(data, now=clock)

    class ReplayHandler(Handler):
        def walking(self):
            return replay

        def log_message(self, *_):
            pass

        def send(self, body, mime="application/json", code=200):
            if isinstance(body, dict):
                for view in (body, body.get("source_status", {})):
                    for event in view.get("events", ()):
                        if claim := citations.get(event["source"]):
                            event["source"] = claim.source
                            event["window_note"] = "Scheduled by date in the historical notice. Hour unavailable."
            return super().send(body, mime, code)

    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        host = f"http://127.0.0.1:{server.server_port}"
        citations = {f"{host}/history/{key}": claim for key, claim in archive.items()}

        def update(moment, *keys):
            nonlocal clock
            rows = []
            for key in keys:
                claim = archive[key]
                assert claim.published_at.date() <= moment.date()
                fixture_url = f"{host}/history/{key}"
                rows.append({"id": f"replay-{key}", "url": fixture_url, "checked_at": moment, "status": "FETCHED",
                             "claims": (replace(claim, source=fixture_url, observed_at=moment),)})
            replay.accept_refresh((calendar(moment), *rows))
            clock = moment

        update(clock, "E02")
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 995}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(host + "/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                page.uncheck("#step-free")
                page.evaluate("""() => {
                    const note = document.createElement('aside');
                    note.textContent = 'HISTORICAL NOTICES · current map · controlled opening hours';
                    note.style.cssText = 'position:fixed;bottom:8px;right:10px;background:#152335;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                    document.body.append(note);
                }""")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                scale = min(box["width"] / 438, box["height"] / 375)
                canvas.click(position={"x": box["width"] / 2 + (x - 325720) * scale,
                                       "y": box["height"] / 2 - (y - 4693440) * scale})

                def photo():
                    page.wait_for_function("[...document.querySelectorAll('#arrival img')].some(img => img.naturalWidth > 0)")

                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                before = response.value.json()
                assert before["status"] == "ROUTE" and before["door"]["node"] == WIDENER_MAIN
                photo()
                page.screenshot(path=output / "01_before_closure.png")

                with page.expect_response("**/walk/plan") as response:
                    update(at(2002, 10, 20), "E02")
                closed = response.value.json()
                assert closed["status"] == "ROUTE" and closed["door"]["node"] == WIDENER_DOOR, closed
                assert closed["arrival_scope"] == "entrance_approach" and 0.7 < closed["door_gap_m"] < 0.8
                page.locator("#route-summary").get_by_text("Entrance renovation", exact=False).wait_for()
                photo()
                page.screenshot(path=output / "02_alternate_approach.png")

                update(at(2003, 4, 13), "E02", "E03")
                early = plan(query, now=clock)
                assert early["status"] == "ROUTE" and early["door"]["node"] == WIDENER_DOOR
                update(at(2003, 4, 14), "E02")
                missing_reopen = plan(query, now=clock)
                assert missing_reopen["status"] == "ROUTE" and missing_reopen["door"]["node"] == WIDENER_DOOR
                with page.expect_response("**/walk/plan") as response:
                    update(at(2003, 4, 14), "E02", "E03")
                active = response.value.json()
                _, after_status = snapshot(clock)
                north = next(door for door in after_status["entrance_options"]["widener"]
                             if door["node"] == WIDENER_MAIN)
                assert north["status"] == "CHECK_ROUTE" and not after_status["events"], after_status
                assert active["status"] == "ROUTE"
                fresh = plan(query, now=clock)
                assert fresh["status"] == "ROUTE" and fresh["door"]["node"] == WIDENER_MAIN
                photo()
                page.screenshot(path=output / "03_planned_reopening.png")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    receipt = {"scope": "publisher history, current surveyed geometry, controlled clock and hours",
               "publisher_html_verified": verified_bytes,
               "exact_historical_hours_known": False, "reopening_observed_at_site": False,
               "source_dates": {key: {"url": claim.source, "effective_local_date": claim.start.date().isoformat(),
                                      "published_local_date": claim.published_at.date().isoformat()}
                                for key, claim in archive.items()},
               "current": results, "browser": {key: row_fields(value) for key, value in {
                   "before": before, "closure": closed, "active_after_scheduled_reopening": active}.items()},
               "replay_controls": {"before_reopening_date": row_fields(early),
                                   "missing_reopen_announcement": row_fields(missing_reopen),
                                   "fresh_route_after_reopen": row_fields(fresh)}}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Historical browser:", before["door"]["node"], closed["door"]["node"], active["door"]["node"])
    print("Fresh request after scheduled reopening:", fresh["door"]["node"])
    print("Current guards:", len(results), "cases passed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "evidence", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--chromium", required=True)
    run(**vars(cli.parse_args()))
