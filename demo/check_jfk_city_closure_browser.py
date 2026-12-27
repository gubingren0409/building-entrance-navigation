"""Exercise the unmodified browser polling flow against the reviewed Cambridge archive."""
import argparse
from datetime import datetime, time, timedelta
import json
from pathlib import Path
from threading import Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from start import Handler, ThreadingHTTPServer
import harvard_live as live
from harvard_jfk_city_replay import CORNER, CROSSING, DAY, END, ORIGIN, SIDEWALK, WEST_LANDING
from harvard_jfk_city_replay import controlled_yard_policy, load_archive
from harvard_notices import at


class ReplayClock(datetime):
    moment = at(DAY, time(10))

    @classmethod
    def now(cls, tz=None):
        return cls.moment.astimezone(tz) if tz else cls.moment.replace(tzinfo=None)


def compare_same_origin(normal, moved, graph, closed):
    assert normal["status"] == moved["status"] == "ROUTE"
    assert normal["gate_names"] == moved["gate_names"] == ["Morgan Gate"]
    assert set(normal["native_arc_ids"]) & closed
    assert not set(moved["native_arc_ids"]) & closed
    assert CROSSING in {graph.arcs[index].way for index in moved["native_arc_ids"]}
    assert moved["distance_m"] > normal["distance_m"]


def trip_input(request):
    return tuple(request.get(key) for key in ("x", "y", "building", "identity", "step_free", "avoid_walkway"))


def exercise(page, url, walk, archive, output):
    graph = walk.nav.graph
    closure, = archive
    closed = closure.mask.affected_arcs
    requests, errors = [], []
    page.on("request", lambda request: requests.append(request.post_data_json) if request.url.endswith("/walk/plan") else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url + "/walk", wait_until="domcontentloaded")
    page.select_option("#destination", "yard_entry")
    page.select_option("#identity", "visitor")
    page.locator("#jfk-map").click()
    for _ in range(3):
        page.locator("#zoom-out").click()
    canvas = page.locator("#campus")
    box = canvas.bounding_box()
    center_x, center_y = page.request.get(url + "/walk/map").json()["jfk_view_center"]
    factor = min(box["width"] / 438, box["height"] / 375) * .55
    east, signal = (graph.positions[node] for node in (ORIGIN, 11728621869))
    x, y = (a + .21 * (b - a) for a, b in zip(east, signal, strict=True))
    canvas.click(position={"x": box["width"] / 2 + (x - center_x) * factor,
                           "y": box["height"] / 2 - (y - center_y) * factor})
    with page.expect_response("**/walk/plan") as response:
        page.locator("#navigate").click()
    normal = response.value.json()
    request = response.value.request.post_data_json
    assert request.get("avoid_walkway") is None
    page.locator("#route-summary").get_by_text("Morgan Gate", exact=False).first.wait_for()
    page.screenshot(path=output / "before_archive_arrival.png", full_page=True)
    control_request = {**request, **dict(zip(("x", "y"), graph.positions[WEST_LANDING]))}
    paired_time = ReplayClock.moment + timedelta(minutes=1)
    fixed_before = walk.plan(request, now=paired_time)
    assert [list(point) for point in fixed_before["route"]] == normal["route"]
    control_before = walk.plan(control_request)
    before = walk.snapshot(ReplayClock.moment)
    assert not before[0].closed_arcs
    with page.expect_response("**/walk/plan", timeout=12000) as response:
        ReplayClock.moment = paired_time
        started = perf_counter()
        walk.reviewed_footway = archive
    moved = response.value.json()
    compare_same_origin(normal, moved, graph, closed)
    assert trip_input(response.value.request.post_data_json) == trip_input(request)
    summary = page.locator("#route-summary")
    notice = summary.get_by_role("link", name="JFK Street sidewalk at Eliot House · Fence installation")
    notice.wait_for()
    elapsed = (perf_counter() - started) * 1000
    assert notice.get_attribute("href") == closure.url
    assert "Replay days June 17–19, 2025" in summary.inner_text()
    page.screenshot(path=output / "after_reviewed_closure.png", full_page=True)
    active = walk.snapshot(ReplayClock.moment)
    assert active[0].closed_arcs == closed
    fixed_after = walk.plan(request, now=paired_time)
    assert [list(point) for point in fixed_after["route"]] == moved["route"]
    compare_same_origin(fixed_before, fixed_after, graph, closed)
    control_after = walk.plan(control_request)
    assert control_before["status"] == control_after["status"] == "ROUTE"
    assert control_before["route"] == control_after["route"]
    unsafe = walk.plan({**request, **dict(zip(("x", "y"), graph.positions[CORNER]))})
    assert unsafe["status"] == "UNKNOWN_START"
    with page.expect_response("**/walk/plan", timeout=12000) as response:
        ReplayClock.moment = END
    outside_period = response.value.json()
    assert outside_period["route"] == normal["route"]
    assert not walk.snapshot(ReplayClock.moment)[0].closed_arcs
    assert not errors and [trip_input(item) for item in requests] == [trip_input(request)] * 3, (errors, requests)
    return {"normal": normal, "after_reviewed_closure": moved, "outside_replay_window": outside_period,
            "control_before": control_before, "control_after": control_after, "unsafe_origin": unsafe,
            "fixed_request_before": fixed_before, "fixed_request_after": fixed_after,
            "fixed_request_time": paired_time.isoformat(),
            "request": request, "control_request": control_request, "browser_requests": requests,
            "closed_arcs": sorted(closed), "closed_way": SIDEWALK, "crossing_way": CROSSING,
            "browser_delivery_to_notice_ms_single_observation": elapsed, "browser_errors": errors,
            "notice_text": closure.event(), "source_observations": "Authentic archival PDF, controlled delivery and clock",
            "yard_access": "controlled public window", "field_observation": None}


def run(args):
    options = {"campus_sources": args.campus, "crosswalk_network": args.crosswalks, "jfk_network": args.jfk,
               "yard_connector": args.yard, "jfk_detour": args.detour, "jfk_eliot_crossing": args.eliot_crossing}
    walk = live.LiveNavigation(**options, reviewed_replay=True)
    loaded = load_archive(args.archive, walk.nav.graph, use_detected_draft=args.detected_draft)
    archive, controls = loaded[:2]
    present_service = live.LiveNavigation(**options)
    present = present_service.snapshot(datetime.now().astimezone())[0]
    assert not (present.closed_arcs & archive[0].mask.affected_arcs)
    policy = controlled_yard_policy(walk.yard_policy)
    args.output.mkdir(parents=True, exist_ok=False)

    class LocalHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *args):
            pass

    with patch.object(live, "datetime", ReplayClock), patch.object(walk.yard_review, "load", return_value=policy):
        with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path=args.chromium)
                    page = browser.new_page(viewport={"width": 1440, "height": 940}, locale="en-US")
                    receipt = exercise(page, f"http://127.0.0.1:{server.server_port}", walk, archive, args.output)
                    browser.close()
            finally:
                server.shutdown()
    receipt["rejected_inputs"] = controls
    receipt["present_service_active_archive_arcs"] = 0
    if args.detected_draft:
        receipt["draft_matched_to_reviewed_scope"] = loaded[2]
    (args.output / "receipt.json").write_text(json.dumps(receipt, indent=2, allow_nan=False), encoding="utf-8")
    print(receipt["normal"]["distance_m"], receipt["after_reviewed_closure"]["distance_m"], len(receipt["closed_arcs"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("campus", "crosswalks", "jfk", "yard", "detour", "eliot-crossing", "archive", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--detected-draft", action="store_true",
                        help="Require the PDF detector's draft to match the separately reviewed JFK scope")
    run(parser.parse_args())
