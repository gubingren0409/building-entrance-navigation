"""Compare routing invalidations when two real city pages carry the same closure."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import perf_counter
from urllib.error import HTTPError
from urllib.parse import urlsplit
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright


def frames(args, browser, first, folder):
    from start import Handler, ThreadingHTTPServer
    import harvard_live as live
    from harvard_warm_notice_trial import ACTIVE, ENDED, ArchivedResponse, RecordedNotice

    class TwoCityPages(RecordedNotice):
        def __init__(self):
            super().__init__(args, folder / "notices.sqlite3")
            receipt = json.loads((args.records / "kiosk_receipt.json").read_bytes())
            raw = (args.records / receipt["html"]).read_bytes()
            assert sha256(raw).hexdigest() == receipt["sha256"]
            self.kiosk = {"id": "KIOSK_PROJECT", "url": receipt["url"], "project_updates": True}
            self.originals = {self.spec["url"]: self.body, self.kiosk["url"]: raw}
            self.available = set()
            self.walk.sources = [self.calendar, self.spec, self.kiosk]

        def get_response(self, request, **_):
            url = request.full_url
            if url not in self.available:
                raise HTTPError(url, 503, "Controlled archive delivery", None, None)
            return ArchivedResponse(self.originals[url], url)

    measurement = []
    fixture = TwoCityPages()
    frame_gate = Lock()
    ordered = [fixture.spec["url"], fixture.kiosk["url"]]
    if first == "Kiosk":
        ordered.reverse()

    class LocalHandler(Handler):
        def walking(self):
            return fixture.walk

        def log_message(self, *args):
            pass

        def do_GET(self):
            with frame_gate:
                super().do_GET()

        def do_POST(self):
            with frame_gate:
                started = perf_counter()
                super().do_POST()
                if urlsplit(self.path).path == "/walk/plan":
                    measurement.append(perf_counter() - started)

    signature = live.event_revision_rows

    def route_signature(events, *, fold_brattle=False):
        return signature(events, fold_brattle=fold_brattle and args.arm == "candidate")

    try:
        with fixture.transport(), patch.object(live, "event_revision_rows", route_signature), \
                ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                fixture.walk.refresh()
                page = browser.new_page(viewport={"width": 1440, "height": 950}, locale="en-US")
                seen, attempts, errors = [], [], []

                def record_route(response):
                    if urlsplit(response.url).path == "/walk/plan" and response.ok:
                        seen.append(response)

                page.on("response", record_route)
                page.on("request", lambda request: attempts.append(request) if urlsplit(request.url).path == "/walk/plan" else None)
                page.on("pageerror", lambda error: errors.append(str(error)))
                base = f"http://127.0.0.1:{server.server_port}"
                page.goto(base + "/walk", wait_until="domcontentloaded")
                page.locator(".location").evaluate("el => el.insertAdjacentText('afterend', 'Two official archives · controlled clock')")
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                scale = min(box["width"]/438, box["height"]/375)
                canvas.click(position={"x": box["width"]/2 + (fixture.query["x"]-325720)*scale,
                                       "y": box["height"]/2 - (fixture.query["y"]-4693440)*scale})

                def status_response(response):
                    return urlsplit(response.url).path == "/walk/status" and response.ok

                with page.expect_response(lambda r: urlsplit(r.url).path == "/walk/plan" and r.ok) as pressed:
                    page.locator("#navigate").click()
                before = pressed.value.json()
                page.locator("#arrival img").wait_for()
                assert before["status"] == "ROUTE" and set(before["native_arc_ids"]) & fixture.walk.nav.brattle_arcs

                def deliver(clock, available):
                    plan_count, attempt_count, timed_count = len(seen), len(attempts), len(measurement)
                    # Compare fully delivered frames. An intentionally staggered
                    # source read and clock transition belong in a separate test.
                    with frame_gate:
                        fixture.clock, fixture.available = clock, set(available)
                        fixture.walk.refresh()
                    # The second completed poll starts after checkStatus has awaited
                    # any plan triggered by the first poll.
                    for _ in range(2):
                        with page.expect_response(status_response, timeout=6500) as poll:
                            pass
                        snapshot = poll.value.json()
                    assert snapshot["evaluated_at"] == clock.isoformat()
                    assert len(seen) - plan_count == len(attempts) - attempt_count
                    return {"source_status": snapshot, "plans": [response.json() for response in seen[plan_count:]],
                            "attempts": len(attempts) - attempt_count, "post_seconds": measurement[timed_count:]}

                first_delivery = deliver(ACTIVE, ordered[:1])
                assert len(first_delivery["plans"]) == 1
                detour = first_delivery["plans"][0]
                assert detour["status"] == "ROUTE" and detour["door"]["node"] == before["door"]["node"]
                assert not set(detour["native_arc_ids"]) & fixture.walk.nav.brattle_arcs
                duplicate = deliver(ACTIVE.replace(minute=1), ordered)
                assert {event["source"] for event in duplicate["source_status"]["events"]} == set(ordered)
                mask = {arc for line in duplicate["source_status"]["restriction_lines"] for arc in line["native_arc_ids"]}
                assert mask == fixture.walk.nav.brattle_arcs
                assert len(duplicate["plans"]) == (args.arm == "baseline")
                if duplicate["plans"]:
                    assert duplicate["plans"][0]["route"] == detour["route"]
                page.locator("#fit").click()
                page.get_by_text("Official source checks", exact=True).click()
                page.screenshot(path=args.records / f"{args.arm}-{first}-mirror.png", full_page=True)
                expiry = deliver(ENDED, ordered)
                assert len(expiry["plans"]) == 1 and expiry["plans"][0]["route"] == before["route"], (
                    [(plan["status"], plan.get("distance_m")) for plan in expiry["plans"]], expiry["source_status"]["events"])
                assert expiry["source_status"]["restriction_lines"] == [] and not errors
                delayed = None
                if args.arm == "candidate":
                    held = []

                    def hold_plan(route):
                        held.append((route, route.fetch()))

                    page.route("**/walk/plan", hold_plan)
                    page.locator("#navigate").click()
                    capture_deadline = perf_counter() + 3
                    while not held and perf_counter() < capture_deadline:
                        page.wait_for_timeout(50)
                    assert len(held) == 1
                    request, archived_plan = held[0]
                    original_status = archived_plan.json()["source_status"]
                    with frame_gate:
                        # Test both a later timestamp and same-tick delivery.
                        fixture.clock = ENDED.replace(minute=2) if first == "E06" else ENDED
                        fixture.available = {fixture.spec["url"]}
                        fixture.walk.refresh()
                    kiosk_row = page.locator("#sources li").filter(has=page.locator(f'a[href="{fixture.kiosk["url"]}"]'))
                    expect(kiosk_row).to_contain_text("unavailable", timeout=5000)
                    current_status = page.request.get(base + "/walk/status").json()
                    assert current_status["revision"] == original_status["revision"]
                    with page.expect_response(lambda r: urlsplit(r.url).path == "/walk/plan" and r.ok):
                        request.fulfill(response=archived_plan)
                    page.locator("#arrival img").wait_for()
                    assert "unavailable" in kiosk_row.inner_text()
                    delayed = {"plan_observation": original_status["evaluated_at"],
                               "latest_observation": current_status["evaluated_at"],
                               "same_route_revision": True, "latest_unavailable_status_remained_visible": True}
                    page.unroute("**/walk/plan", hold_plan)
                page.close()
            finally:
                server.shutdown()
    finally:
        fixture.walk.notice_state.close()
    return {"first_source": first, "source_order": ordered, "active_mask": sorted(mask), "before": before,
            "first_delivery": first_delivery, "duplicate": duplicate, "after_end_recheck": expiry,
            "delayed_plan_response": delayed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("crosswalks", "campus", "jfk", "yard", "detour", "records"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--chromium", required=True)
    parser.add_argument("--arm", choices=("baseline", "candidate"), required=True)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(executable_path=args.chromium)
        try:
            results = []
            for first in ("E06", "Kiosk"):
                with TemporaryDirectory(prefix="harvard-duplicate-") as temp:
                    results.append(frames(args, chromium, first, Path(temp)))
        finally:
            chromium.close()
    result = {"comparison": args.arm, "historical_clock_delivery_and_access_controlled": True,
              "new_live_publication_observed": False, "field_reopening_observed": False, "replays": results}
    (args.records / f"browser_{args.arm}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in results:
        print(item["first_source"], [len(item[key]["plans"]) for key in ("first_delivery", "duplicate", "after_end_recheck")])


if __name__ == "__main__":
    main()
