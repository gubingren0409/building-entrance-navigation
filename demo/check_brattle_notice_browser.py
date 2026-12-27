"""Exercise dynamic closure explanation against a real backend with a historical clock."""
import argparse
from dataclasses import replace
from datetime import datetime, time, timedelta
from pathlib import Path
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit
import json
import math

from playwright.sync_api import sync_playwright


def reposition_during_closure(page, graph, initial_point, detour, output):
    canvas = page.locator("#campus")
    bounds = canvas.bounding_box()
    xs, ys = zip(*detour["route"])
    center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    units = min(bounds["width"] / (max(xs) - min(xs) + 32), bounds["height"] / (max(ys) - min(ys) + 32))
    zoom = min(5, units / min(bounds["width"] / 438, bounds["height"] / 375))
    page.get_by_role("button", name="Reset map view").click()
    native = detour["native_arc_ids"]
    later = graph.positions[graph.arcs[native[min(5, len(native) - 1)]].end]
    closed = {index for line in detour["source_status"]["restriction_lines"] for index in line["native_arc_ids"]}

    def select(point, map_center=center, map_zoom=zoom):
        current = canvas.bounding_box()
        scale = min(current["width"] / 438, current["height"] / 375) * map_zoom
        pixel = {"x": current["width"] / 2 + (point[0] - map_center[0]) * scale,
                 "y": current["height"] / 2 - (point[1] - map_center[1]) * scale}
        assert 0 < pixel["x"] < current["width"] and 0 < pixel["y"] < current["height"], pixel
        with page.expect_response(lambda response: urlsplit(response.url).path == "/walk/plan" and response.ok) as routed:
            canvas.click(position=pixel, timeout=6000)
        return routed.value.json(), routed.value.request.post_data_json

    moved, moved_request = select(later)
    assert moved["status"] == "ROUTE", moved
    assert moved_request["preferred_door"] == detour["door"]["node"] == moved["door"]["node"]
    assert math.dist(moved["start"], later) < 1.3
    assert moved["distance_m"] < detour["distance_m"] - 5
    assert not closed.intersection(moved["native_arc_ids"])
    page.locator("#arrival img").wait_for()
    assert page.locator("#route-summary").get_by_role("link", name="Brattle Street crosswalks · Crosswalk resurfacing").count() == 0
    page.screenshot(path=output / "updated_position.png", full_page=True)

    inside = graph.polygon(29725638).representative_point()
    rejected, invalid_request = select((inside.x, inside.y))
    assert rejected["status"] != "ROUTE"
    page.locator("#walking-steps").wait_for(state="hidden")
    assert invalid_request["preferred_door"] == detour["door"]["node"]

    page.get_by_role("button", name="Reset map view").click()
    restored, restore_request = select(initial_point, (325720, 4693440), 1)
    assert restored["status"] == "ROUTE" and math.dist(restored["start"], detour["start"]) < 1.3
    assert restore_request["preferred_door"] == detour["door"]["node"]
    assert not closed.intersection(restored["native_arc_ids"])
    page.locator("#walking-steps").wait_for()
    return {"moved": moved, "moved_request": moved_request, "rejected": rejected,
            "restored_during_closure": restored, "initial_detour_m": detour["distance_m"]}


def verify(crosswalk, campus, output, chromium, check_deadline=False, offline_deadline=False, retry_closure=False,
           reviewed_footway=None, jfk=None, moving_position=False, experimental_prefix_reuse=False):
    from start import Handler, LiveNavigation, ThreadingHTTPServer
    from harvard_brattle_replay import load_notice
    from harvard_notices import at

    source = json.loads((crosswalk / "e06_receipt.json").read_bytes())
    claim = load_notice(crosswalk, source)
    day = claim.start.date()
    unmapped = replace(claim, key="control:unmapped-crosswalk", target="unmapped_crossing", mode="unknown",
                       reason="Controlled unmatched location from the same URL")

    class HistoricalNavigation(LiveNavigation):
        def snapshot(self, now=None):
            return super().snapshot(now or self.test_clock)

        def plan(self, data, *, now=None):
            return super().plan(data, now=now or self.test_clock)

        def set_clock(self, when, *, calendar_close=time(23)):
            self.test_clock = when
            self.accept_refresh((
                {"id": "E06", "url": source["url"], "status": "FETCHED", "checked_at": when,
                 "claims": [unmapped] if reviewed_footway else [claim, unmapped]},
                {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
                 "checked_at": when, "claims": [], "calendar": (day, {"widener": [(at(day, time(6)), at(day, calendar_close))]})},
            ))

    walking = HistoricalNavigation(campus_sources=campus, crosswalk_network=crosswalk / "brattle_reviewed_osm.json",
                                   jfk_network=jfk, reviewed_footway=reviewed_footway,
                                   reviewed_replay=reviewed_footway is not None, moving_origin=experimental_prefix_reuse)
    notice_key = walking.reviewed_footway[0].mask.claim_id if reviewed_footway else claim.key
    baseline_policy = walking.yard_policy
    historical_policy = replace(baseline_policy, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                                public_from=day, public_through=day, observed=day,
                                data={**baseline_policy.data, "status_basis": "Historical replay with controlled Yard access."})
    walking.yard_review.load = lambda: historical_policy
    before = claim.start - timedelta(minutes=10)
    during = claim.start + timedelta(minutes=2)
    after = claim.end + timedelta(minutes=1)
    walking.set_clock(before)

    class ReplayHandler(Handler):
        def walking(self):
            return walking

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.wait_for_function("document.querySelector('#sources').children.length > 0")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                page.locator("#step-free").uncheck()
                point = walking.nav.graph.positions[7628615011]
                bounds = page.locator("#campus").bounding_box()
                scale = min(bounds["width"] / 438, bounds["height"] / 375)
                click = {"x": bounds["width"] / 2 + (point[0] - 325720) * scale,
                         "y": bounds["height"] / 2 - (point[1] - 4693440) * scale}
                page.locator("#campus").click(position=click)

                def is_route(response):
                    return urlsplit(response.url).path == "/walk/plan" and response.ok

                with page.expect_response(is_route) as initial:
                    page.get_by_role("button", name="Start walking directions").click()
                first = initial.value.json()
                assert first["status"] == "ROUTE", first
                summary = page.locator("#route-summary")
                if check_deadline:
                    deadline = datetime.fromisoformat(first["revalidate_at"])
                    next_tick = deadline + timedelta(milliseconds=50)
                    assert before < deadline < next_tick < claim.start
                    assert walking.snapshot(next_tick)[1]["revision"] == first["source_status"]["revision"]
                    if offline_deadline:
                        # The active browser loses status connectivity while the published absolute deadline is near.
                        def drop_status(route):
                            route.abort()

                        page.route("**/walk/status", drop_status)
                        walking.set_clock(deadline - timedelta(seconds=2.5))
                        with page.expect_response(is_route) as still_legal:
                            page.get_by_role("button", name="Start walking directions").click()
                        before_offline = still_legal.value.json()
                        assert before_offline["status"] == "ROUTE"
                        assert before_offline["revalidate_at"] == deadline.isoformat()
                        summary.get_by_text("Route needs recheck").wait_for(timeout=9000)
                        assert not page.locator("#walking-steps").is_visible()
                        assert not page.locator("#arrival").is_visible()
                        output.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=output / "00_offline_expiry.png", full_page=True)
                    with page.expect_response(is_route) as checked:
                        walking.set_clock(next_tick)
                        if offline_deadline:
                            page.unroute("**/walk/status", drop_status)
                    forecast = checked.value.json()
                    assert forecast["status"] == "ROUTE", forecast
                    assert forecast["source_status"]["revision"] == first["source_status"]["revision"]
                    assert not forecast["source_status"]["restriction_lines"] and not forecast["events"]
                    assert forecast["planned_avoidance"][0]["key"] == notice_key
                    assert forecast["planned_avoidance"][0]["source"] == source["url"]
                    assert forecast["door"]["node"] == first["door"]["node"]
                    summary.get_by_text("planned restriction during your estimated walk", exact=False).wait_for()
                    assert page.locator("#arrival").is_visible()
                    output.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=output / "01_departure_cutoff.png", full_page=True)
                    with page.expect_response(is_route) as routed:
                        walking.set_clock(during)
                    alternate = routed.value.json()
                    assert alternate["status"] == "ROUTE", alternate
                    active_arcs = {arc for item in alternate["source_status"]["restriction_lines"]
                                   for arc in item["native_arc_ids"]}
                    assert active_arcs.intersection(first["native_arc_ids"])
                    assert not active_arcs.intersection(alternate["native_arc_ids"])
                    assert not active_arcs.intersection(forecast["native_arc_ids"])
                    assert forecast["route"] == alternate["route"]
                    entrance = page.locator("#arrival")
                    entrance.wait_for()
                    notice = summary.get_by_role("link", name="Brattle Street crosswalks · Crosswalk resurfacing")
                    notice_details = {}

                    def capture_active_notice(label):
                        page.screenshot(path=output / f"{label}.png", full_page=True)
                        assert notice.count() == 1, summary.inner_text()
                        assert notice.get_attribute("href") == source["url"]
                        detail = notice.locator("..").inner_text()
                        assert all(value in detail for value in ("Oct 1", "7:00 AM", "3:00 PM")), detail
                        assert "planned restriction during your estimated walk" not in summary.inner_text()
                        assert unmapped.reason not in summary.inner_text()
                        notice_details[label] = detail

                    capture_active_notice("02_active_same_route")
                    with page.expect_response(is_route) as refreshed:
                        walking.set_clock(during + timedelta(seconds=1), calendar_close=time(22))
                    same_detour = refreshed.value.json()
                    assert same_detour["status"] == "ROUTE" and same_detour["route"] == alternate["route"]
                    assert same_detour["source_status"]["revision"] != alternate["source_status"]["revision"]
                    entrance.wait_for()
                    capture_active_notice("03_unrelated_calendar_update")

                    with page.expect_response(is_route) as restored:
                        walking.set_clock(after)
                    released = restored.value.json()
                    assert released["status"] == "ROUTE" and released["route"] == first["route"]
                    assert not released["source_status"]["restriction_lines"]
                    summary.get_by_text("Route updated · -65 m", exact=False).wait_for()
                    assert notice.count() == 0
                    page.screenshot(path=output / "04_released.png", full_page=True)
                    assert not errors, errors
                    receipt = {"conditions": "Historical official plan and controlled start clock, actual browser and real map",
                               "departure_cutoff": deadline.isoformat(), "simulated_check_at": next_tick.isoformat(),
                               "official_closure_start": claim.start.isoformat(), "unchanged_source_revision": True,
                               "browser_status_unavailable_at_cutoff": offline_deadline,
                               "first_route": first, "before_closure_recheck": forecast, "alternate_after_start": alternate,
                               "same_detour_after_calendar_update": same_detour, "route_after_release": released,
                               "active_notice_details": notice_details,
                               "seconds_before_active_closure": (claim.start - next_tick).total_seconds(), "page_errors": errors}
                    (output / "departure_deadline.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
                    print("Earlier departure was rechecked before the notice became active", receipt["seconds_before_active_closure"])
                    browser.close()
                    return
                faults = []
                if retry_closure:
                    def fail_first_diversion(route):
                        if faults:
                            route.continue_()
                            return
                        faults.append(perf_counter())
                        route.fulfill(status=503, body="Controlled transient response")

                    page.route("**/walk/plan", fail_first_diversion)
                with page.expect_response(is_route, timeout=9000) as diverted:
                    walking.set_clock(during)
                    if retry_closure:
                        summary.get_by_text("Unable to refresh route", exact=True).wait_for()
                        assert not page.locator("#walking-steps").is_visible()
                second = diverted.value.json()
                retry_seconds = perf_counter() - faults[0] if retry_closure else None
                assert second["status"] == "ROUTE", second
                notice = summary.get_by_role("link", name="Brattle Street crosswalks · Crosswalk resurfacing")
                notice.wait_for(timeout=5000)
                assert notice.get_attribute("href") == source["url"]
                detail = notice.locator("..").inner_text()
                assert "Oct 1" in detail and "7:00 AM" in detail and "3:00 PM" in detail, detail
                assert "Route updated" in summary.inner_text()
                first_arcs, second_arcs = (set(row["native_arc_ids"]) for row in (first, second))
                closed = {arc for item in second["source_status"]["restriction_lines"] for arc in item["native_arc_ids"]}
                assert first_arcs & closed and not second_arcs & closed
                bound_notices = [event for line in second["source_status"]["restriction_lines"] for event in line["notices"]]
                assert bound_notices and all(event["source"] == source["url"] and event["key"] == notice_key
                                             for event in bound_notices)
                if reviewed_footway:
                    assert "Historical schedule replay" in detail
                assert any(event["key"] == unmapped.key for event in second["events"])
                assert unmapped.reason not in summary.inner_text()
                entrance = page.locator("#arrival")
                image = entrance.get_by_role("img", name="Widener’s Massachusetts Avenue entrance, photographed in 2015.")
                image.wait_for()
                page.wait_for_function("document.querySelector('#arrival img').naturalWidth > 0")
                credit = entrance.get_by_role("link", name="giggel · Wikimedia Commons")
                license_link = entrance.get_by_role("link", name="CC BY 3.0")
                assert credit.get_attribute("href") == second["door"]["photo_source"]
                assert license_link.get_attribute("href") == "https://creativecommons.org/licenses/by/3.0/"
                assert second["door"]["map_object"] == 1727
                delta = second["distance_m"] - first["distance_m"]
                assert abs(delta - 64.96) < 1.6, delta
                output.mkdir(parents=True, exist_ok=True)
                if moving_position:
                    page.screenshot(path=output / "brattle_dynamic_notice.png", full_page=True)
                movement = (reposition_during_closure(page, walking.nav.graph, point, second, output)
                            if moving_position else None)
                page.get_by_role("button", name="Reset map view").click()
                if not moving_position:
                    page.screenshot(path=output / "brattle_dynamic_notice.png", full_page=True)
                with page.expect_response(is_route) as restored:
                    walking.set_clock(after)
                third = restored.value.json()
                assert third["status"] == "ROUTE", third
                assert not third["source_status"]["restriction_lines"]
                page.get_by_text("Route updated · -65 m", exact=False).wait_for()
                assert notice.count() == 0
                if moving_position:
                    assert third["door"]["node"] == first["door"]["node"]
                    assert math.dist(third["start"], first["start"]) < 1.3
                    assert abs(third["distance_m"] - first["distance_m"]) < 1.3
                else:
                    assert third["route"] == first["route"]
                assert not errors, errors
                receipt = {"conditions": "Historical official plan, controlled time and entrance permissions, real routing and browser events",
                           "activation": "reviewed manifest" if reviewed_footway else "automatic notice recognition",
                           "experimental_prefix_reuse": experimental_prefix_reuse,
                           "movement": movement,
                           "notice": detail, "click_pixels": click, "changed_distance_m": delta,
                           "arrival_photo": {"source": second["door"]["photo_source"], "map_object": 1727,
                                             "license": second["door"]["photo_license"], "capture_year": 2015},
                           "negative_control": {"reason": unmapped.reason, "displayed_as_route_notice": False},
                           "retry_control": {"controlled_failed_post_count": len(faults), "success_after_seconds": retry_seconds},
                           "before": first, "during": second, "after": third, "page_errors": errors}
                (output / "brattle_dynamic_notice.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
                print("Dynamic notice, official source, time window and historical recovery verified", round(delta, 2))
                browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--departure-deadline", action="store_true")
    parser.add_argument("--offline-deadline", action="store_true")
    parser.add_argument("--retry-closure", action="store_true")
    parser.add_argument("--reviewed-footway", type=Path)
    parser.add_argument("--jfk", type=Path)
    parser.add_argument("--moving-position", action="store_true")
    parser.add_argument("--experimental-prefix-reuse", action="store_true")
    arguments = parser.parse_args()
    verify(arguments.crosswalk.resolve(), arguments.campus.resolve(), arguments.output.resolve(), arguments.chromium,
           arguments.departure_deadline or arguments.offline_deadline, arguments.offline_deadline, arguments.retry_closure,
           arguments.reviewed_footway and arguments.reviewed_footway.resolve(), arguments.jfk and arguments.jfk.resolve(),
           arguments.moving_position, arguments.experimental_prefix_reuse)
