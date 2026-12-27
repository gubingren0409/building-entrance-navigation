"""Verify a directly fetched visitor window and a separate controlled publisher edit."""
import argparse
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from check_winter_entry_browser import STREET_NODE, is_plan
from start import Handler, LiveNavigation, ThreadingHTTPServer
import harvard_live as sources
from harvard_public_yard import VISITOR_SOURCE_ID, VISITOR_URL


class ControlledResponse(BytesIO):
    url = VISITOR_URL

    def __init__(self):
        super().__init__(b"<p>The Harvard University Visitor Center is closed for winter recess from December 24 through January 2. "
                         b"During this time Harvard Yard remains open to the public.</p>")
        self.headers = Message()
        self.headers["Content-Type"] = "text/html; charset=utf-8"


def verify(args):
    args.output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as temp:
        walk = LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                              jfk_network=args.jfk, yard_connector=args.yard,
                              notice_state_path=Path(temp) / "notices.sqlite3")

        class LocalHandler(Handler):
            def walking(self):
                return walk

            def log_message(self, *args):
                pass

        refresh_errors = []

        def refresh():
            try:
                walk.refresh()
            except Exception as error:
                refresh_errors.append(str(error))

        with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            refresher = Thread(target=refresh, daemon=True)
            refresher.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=args.chromium)
                    page = browser.new_page(viewport={"width": 1410, "height": 900}, locale="en-US")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                    page.locator("#source-box summary").click()
                    page.wait_for_function("document.querySelector('#gate-status').textContent.includes('Harvard Visit dates matched')",
                                           timeout=60000)
                    page.select_option("#identity", "visitor")
                    x, y = walk.nav.graph.positions[STREET_NODE]
                    canvas = page.locator("#campus")
                    box = canvas.bounding_box()
                    scale = min(box["width"] / 438, box["height"] / 375)
                    canvas.click(position={"x": box["width"] / 2 + (x - 325720) * scale,
                                           "y": box["height"] / 2 - (y - 4693440) * scale})
                    with page.expect_response(is_plan) as initial:
                        page.get_by_role("button", name="Find an alternative to Dexter Gate").click()
                    actual = initial.value.json()
                    assert actual["status"] == "ROUTE" and actual["gate_names"] == ["Morgan Gate"], actual
                    published = actual["source_status"]["yard_access"]["public_source_check"]
                    assert published["status"] == "PUBLISHED_DATES_MATCH" and published["published_period"] == "12-24/01-03"
                    request = initial.value.request.post_data_json
                    page.locator("#arrival").get_by_text("Morgan Gate", exact=False).wait_for()
                    page.screenshot(path=args.output / "direct_visitor_source.png", full_page=True)

                    refresher.join(25)
                    assert not refresher.is_alive() and not refresh_errors, refresh_errors
                    official_batch = walk.rows
                    spec = next(row for row in walk.sources if row["id"] == VISITOR_SOURCE_ID)

                    def replace_visitor(row):
                        walk.accept_refresh((*[other for other in official_batch if other["id"] != VISITOR_SOURCE_ID], row))

                    with patch.object(sources, "urlopen", return_value=ControlledResponse()):
                        altered = sources.check_source(spec)
                    assert altered["visit_public_window"] == "12-24/01-02"
                    with page.expect_response(is_plan, timeout=10000) as update:
                        changed_at = perf_counter()
                        replace_visitor(altered)
                    blocked = update.value.json()
                    latency = perf_counter() - changed_at
                    assert blocked["status"] == "GATE_ACCESS_UNCERTAIN", blocked
                    assert blocked["source_status"]["yard_access"]["public_source_check"]["status"] == "REVIEW_REQUIRED"
                    assert blocked["source_status"]["yard_access"]["entry_gates"] == actual["source_status"]["yard_access"]["entry_gates"]
                    page.get_by_text("does not confirm the reviewed public-entry dates", exact=False).wait_for()
                    assert page.locator("#arrival").is_hidden()

                    latest_unavailable = {**spec, "checked_at": altered["checked_at"], "status": "UNAVAILABLE",
                                          "error": "Controlled acquisition failure"}
                    replace_visitor(latest_unavailable)
                    held = walk.plan(request)
                    assert held["status"] == blocked["status"]
                    assert held["source_status"]["revision"] == blocked["source_status"]["revision"]

                    observed = sources.check_source(spec)
                    assert observed["status"] == "FETCHED" and observed["visit_public_window"] == "12-24/01-03", observed
                    with page.expect_response(is_plan, timeout=10000) as release:
                        replace_visitor(observed)
                    restored = release.value.json()
                    assert restored["status"] == "ROUTE" and restored["route"] == actual["route"], restored
                    assert not errors, errors
                    browser.close()
            finally:
                server.shutdown()
                refresher.join(25)
                if not refresher.is_alive():
                    walk.notice_state.close()
    return {"published_route": actual, "request": request, "controlled_changed_notice": blocked,
            "controlled_outage_after_change": held, "official_reread_route": restored,
            "controlled_change_to_response_seconds": latency, "field_passage_observed": False,
            "publisher_change_observed": False, "browser_errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium", required=True)
    args = parser.parse_args()
    result = verify(args)
    (args.output / "receipt.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    for name in ("published_route", "controlled_changed_notice", "controlled_outage_after_change", "official_reread_route"):
        row = result[name]
        print(name, row["status"], row.get("gate_names"), row["source_status"]["yard_access"]["public_source_check"]["status"])
