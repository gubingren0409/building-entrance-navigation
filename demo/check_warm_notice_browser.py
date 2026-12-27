"""Show automatic rerouting after an archived official notice reaches the warm service."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import sync_playwright


def observe_weekly_advisory(page, walk, receipt, plan_requests):
    advisory = receipt["advisory"]
    assert advisory["status"] == "PARSED" and advisory["archived"]
    assert advisory["review_required"] and advisory["activation"] is None
    assert not advisory["clears_previous_restrictions"]
    previous_response = page.request.get(urljoin(page.url, "/walk/status"))
    assert previous_response.ok
    previous = previous_response.json()
    plan_count = len(plan_requests)

    def is_status(response):
        return urlsplit(response.url).path == "/walk/status" and response.ok

    with page.expect_response(is_status, timeout=8500) as updated:
        with walk.lock:
            walk.weekly_minutes = advisory
    assert updated.value.json()["weekly_minutes"]["report_sha256"] == advisory["report_sha256"]
    item = page.locator("#sources li").filter(has_text="Cambridge construction minutes")
    page.wait_for_function("document.querySelector('#sources').textContent.includes('archived report')")
    assert item.locator("a").get_attribute("href") == advisory["report_url"]
    with page.expect_response(is_status, timeout=8500) as next_poll:
        pass
    status = next_poll.value.json()
    assert status["revision"] == previous["revision"]
    assert status["restriction_lines"] == previous["restriction_lines"]
    assert status["events"] == previous["events"]
    assert len(plan_requests) == plan_count
    assert page.locator("#walking-steps").is_visible() and page.locator("#arrival img").is_visible()
    fields = ("revision", "restriction_lines", "events")
    return {"capture": receipt, "revision": status["revision"], "route_requests_added": 0,
            "before_status": {key: previous[key] for key in fields},
            "after_status": {key: status[key] for key in fields},
            "plan_requests_before": plan_count, "plan_requests_after": len(plan_requests),
            "stable_active_restrictions": len(status["restriction_lines"]), "browser_text": item.text_content()}


def arrival_photo(page, route):
    photo = page.get_by_role("img", name="Widener’s Massachusetts Avenue entrance, photographed in 2015.")
    photo.wait_for()
    page.wait_for_function("document.querySelector('#arrival img').naturalWidth > 0")
    src = photo.evaluate("el => el.currentSrc")
    assert urlsplit(src).hostname == "127.0.0.1", src
    response = page.request.get(src)
    assert response.ok and route["door"]["map_object"] == 1727
    assert page.locator("#arrival").get_by_role("link", name="giggel · Wikimedia Commons").get_attribute("href") == route["door"]["photo_source"]
    return {"map_object": route["door"]["map_object"], "source": route["door"]["photo_source"],
            "file_sha256": sha256(response.body()).hexdigest()}


def verify(args):
    for field in ("crosswalks", "campus", "jfk", "yard", "detour", "output"):
        setattr(args, field, getattr(args, field).resolve())
    from start import Handler, ThreadingHTTPServer
    from check_brattle_notice_browser import reposition_during_closure
    from harvard_notice_archive import export_archive
    from harvard_warm_notice_trial import ACTIVE, ENDED, LATE_ACTIVE, DiscoveredRecordedNotice, RecordedNotice

    args.output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(prefix="harvard-browser-warm-") as temp:
        record = DiscoveredRecordedNotice if args.discovered else RecordedNotice
        fixture = record(args, Path(temp) / "notices.sqlite3")
        walk = fixture.walk
        if args.weekly_receipt:
            walk.weekly_minutes = {"source": args.weekly_receipt["advisory"]["source"], "status": "CHECKING"}
        controlled_wait = Event()
        failures = []

        class LocalHandler(Handler):
            def walking(self):
                return walk

            def log_message(self, *args):
                pass

        def start_refresh():
            try:
                walk.refresh()
            except Exception as error:
                failures.append(str(error))

        worker = Thread(target=start_refresh, daemon=True)
        try:
            with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server, fixture.transport():
                Thread(target=server.serve_forever, daemon=True).start()
                try:
                    with sync_playwright() as playwright:
                        browser = playwright.chromium.launch(executable_path=args.chromium)
                        page = browser.new_page(viewport={"width": 1440, "height": 950}, locale="en-US")
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        plans = []
                        page.on("request", lambda request: plans.append(request.post_data_json)
                                if request.method == "POST" and urlsplit(request.url).path == "/walk/plan" else None)
                        page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                        replay_label = ("October 2026 archive · controlled new article URL" if args.discovered
                                        else "October 2026 archive · controlled chronology")
                        page.locator(".location").evaluate("(el, text) => el.insertAdjacentText('afterend', text)", replay_label)
                        page.select_option("#destination", "widener")
                        page.select_option("#identity", "harvard_id")
                        canvas = page.locator("#campus")
                        box = canvas.bounding_box()
                        factor = min(box["width"]/438, box["height"]/375)
                        canvas.click(position={"x": box["width"]/2 + (fixture.query["x"]-325720)*factor,
                                               "y": box["height"]/2 - (fixture.query["y"]-4693440)*factor})

                        def is_route(response):
                            return urlsplit(response.url).path == "/walk/plan" and response.ok

                        with page.expect_response(is_route) as initial:
                            page.locator("#navigate").click()
                        before = initial.value.json()
                        assert before["status"] == "ROUTE" and not before["source_status"]["restriction_lines"], before
                        assert set(before["native_arc_ids"]) & walk.nav.brattle_arcs
                        photo_before = arrival_photo(page, before) if args.exercise_movement else None
                        if args.discovered:
                            page.locator("#fit").click()
                        page.screenshot(path=args.output / "before_source_receipt.png", full_page=True)
                        x, y = walk.nav.graph.positions[8729088294]
                        control = {"x": x, "y": y, "building": "yard_entry", "identity": "visitor", "step_free": False}
                        control_before = walk.plan(control)
                        assert control_before["status"] == "ROUTE" and not walk.nav.brattle_arcs.intersection(
                            control_before.get("native_arc_ids", ()))

                        if not args.discovered:
                            fixture.discover_release = controlled_wait
                        fixture.clock = ACTIVE
                        with page.expect_response(is_route, timeout=7000) as changed:
                            worker.start()
                            assert fixture.discovery_entered.wait(2)
                        receipt_to_browser = perf_counter() - fixture.official_received_at
                        diversion = changed.value.json()
                        assert diversion["status"] == "ROUTE", diversion
                        if not args.discovered:
                            assert not controlled_wait.is_set() and worker.is_alive(), diversion
                        else:
                            assert any(event["source"] == fixture.spec["url"] for event in diversion["source_status"]["events"])
                        assert diversion["door"]["node"] == before["door"]["node"]
                        assert not set(diversion["native_arc_ids"]) & walk.nav.brattle_arcs
                        assert diversion["distance_m"] > before["distance_m"]
                        assert {line["native_arc_ids"][0] for line in diversion["source_status"]["restriction_lines"]}
                        page.locator("#route-summary").get_by_text("Crosswalk resurfacing", exact=False).wait_for()
                        page.locator("#arrival img").wait_for()
                        control_after = walk.plan(control)
                        assert control_after["route"] == control_before["route"]
                        if args.discovered:
                            page.locator("#fit").click()
                        page.screenshot(path=args.output / "notice_active_detour.png", full_page=True)
                        controlled_wait.set()
                        worker.join(6)
                        assert not worker.is_alive() and not failures
                        photo_during = arrival_photo(page, diversion) if args.exercise_movement else None
                        weekly = observe_weekly_advisory(page, walk, args.weekly_receipt, plans) if args.weekly_receipt else None
                        if weekly:
                            item = page.locator("#sources li").filter(has_text="Cambridge construction minutes")
                            item.evaluate("el => { el.closest('details').open = true; }")
                            page.screenshot(path=args.output / "active_with_weekly_advisory.png", full_page=True)
                            item.evaluate("el => { el.closest('details').open = false; }")
                        point = (fixture.query["x"], fixture.query["y"])
                        movement = (reposition_during_closure(page, walk.nav.graph, point, diversion, args.output)
                                    if args.exercise_movement else None)

                        browser_query = changed.value.request.post_data_json
                        fixture.clock = LATE_ACTIVE
                        if args.discovered:
                            fixture.listed = False
                            article_fetches = fixture.article_fetches
                        walk.refresh()
                        if args.discovered:
                            assert fixture.article_fetches == article_fetches + 1
                        latest = walk.plan(browser_query)
                        assert [tuple(p) for p in latest["route"]] == [tuple(p) for p in diversion["route"]]
                        with page.expect_response(is_route, timeout=8500) as unavailable:
                            fixture.clock = ENDED
                            still_held = walk.plan(browser_query)
                            assert still_held["route"] == latest["route"]
                            assert any(e["phase"] == "stale_pending_release" for e in still_held["source_status"]["events"])
                            fixture.source_mode = "outage"
                            walk.refresh()
                        during_outage = unavailable.value.json()
                        if movement:
                            assert during_outage["native_arc_ids"] == movement["restored_during_closure"]["native_arc_ids"]
                            assert math.dist(during_outage["start"], diversion["start"]) < 1.3
                        else:
                            assert during_outage["route"] == diversion["route"]
                        assert {row["id"]: row["status"] for row in during_outage["source_status"]["sources"]}[fixture.spec["id"]] == "UNAVAILABLE"

                        fixture.source_mode = "archive"
                        fixture.clock = ENDED.replace(minute=2)
                        with page.expect_response(is_route, timeout=8500) as restored:
                            walk.refresh()
                        result = restored.value.json()
                        assert result["status"] == "ROUTE"
                        if movement:
                            assert result["native_arc_ids"] == before["native_arc_ids"]
                            assert math.dist(result["start"], before["start"]) < 1.3
                        else:
                            assert result["route"] == before["route"]
                        assert not result["source_status"]["restriction_lines"]
                        assert page.locator("#walking-steps").is_visible() and not errors, errors
                        photo_after = arrival_photo(page, result) if args.exercise_movement else None
                        if photo_before:
                            assert photo_before == photo_during == photo_after
                        if args.discovered:
                            page.locator("#fit").click()
                        page.screenshot(path=args.output / "after_authenticated_schedule_check.png", full_page=True)
                        browser.close()
                finally:
                    controlled_wait.set()
                    server.shutdown()
        finally:
            if worker.ident is not None:
                worker.join(8)
            if not worker.is_alive():
                walk.notice_state.close()
        if args.export_archive:
            archive = export_archive(walk.notice_state.path, args.output / "publisher_export")
            assert len(archive["receipts"]) == 2
            assert [row["phase"] for row in archive["receipts"]] == ["within_window", "after_window_read"]
            assert all(row["digest"] == fixture.receipt["sha256"] for row in archive["receipts"])
    output = {"raw_notice_sha256": fixture.receipt["sha256"], "notice_url": fixture.spec["url"],
              "original_notice_url": fixture.receipt["url"], "discovery_url_and_index_controlled": args.discovered,
              "historical_clock_and_delivery_controlled": True, "source_outage_controlled": True,
              "field_reopening_observed": False, "browser_path_before": before, "after_active_notice": diversion,
              "receipt_to_browser_s": receipt_to_browser, "optional_discovery_still_waiting": not args.discovered,
              "unaffected_control_m": control_before["distance_m"], "unaffected_control_identical": True,
              "before_end_route_held_without_new_receipt": still_held, "after_outage": during_outage,
              "after_authenticated_schedule_recheck": result, "browser_errors": errors}
    if args.exercise_movement:
        output.update(movement=movement, arrival_photo=photo_during, browser_plan_requests=plans)
    if weekly:
        output["weekly_advisory_replay"] = weekly
    if args.discovered:
        output["article_fetches_including_failure"] = fixture.article_fetches
        output["removed_from_index_then_rechecked"] = True
    (args.output / "receipt.json").write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(before["distance_m"], diversion["distance_m"], result["distance_m"], receipt_to_browser)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("crosswalks", "campus", "jfk", "yard", "detour", "output"):
        parser.add_argument(label, type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--discovered", action="store_true", help="Replay via a controlled new DPW article on the news index.")
    parser.add_argument("--export-archive", action="store_true", help="Export the verified original responses from the route replay.")
    parser.add_argument("--exercise-movement", action="store_true", help="Exercise manual position changes on the active route.")
    parser.add_argument("--weekly-receipt", type=Path, help="Real weekly advisory captured outside the controlled replay clock.")
    args = parser.parse_args()
    if args.weekly_receipt:
        args.weekly_receipt = json.loads(args.weekly_receipt.read_bytes())
    verify(args)
