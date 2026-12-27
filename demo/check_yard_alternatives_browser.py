"""Exercise an actual browser across a controlled Yard gate restriction and release."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from start import Handler, LAUNCH_DIR, LiveNavigation, ThreadingHTTPServer
from harvard_yard_gate_alternatives_check import DAY, gate_claims, observe


class ControlledNavigation(LiveNavigation):
    def snapshot(self, now=None):
        return super().snapshot(now or self.controlled_clock)

    def plan(self, data, *, now=None):
        return super().plan(data, now=now or self.controlled_clock)

    def receive(self, when, claims):
        observe(self, when, claims)
        self.controlled_clock = when


def verify(campus, crosswalk, jfk, connector, output, chromium):
    app = ControlledNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk,
                               yard_connector=connector)
    morgan = gate_claims("Morgan")
    both = gate_claims("Morgan", "Solomon")
    app.receive(DAY + timedelta(hours=11, minutes=45), morgan)

    class BrowserHandler(Handler):
        def walking(self):
            return app

        def log_message(self, *args):
            pass

    output.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", 0), BrowserHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 920})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.locator("#source-box summary").click()
                page.get_by_text("Controlled gate input for replay", exact=True).wait_for()
                page.select_option("#destination", "widener")
                page.select_option("#identity", "harvard_id")
                page.locator("#step-free").uncheck()
                x, y = app.nav.graph.positions[7631495429]
                map_box = page.locator("#campus").bounding_box()
                scale = min(map_box["width"] / 438, map_box["height"] / 375)
                click = {"x": map_box["width"] / 2 + (x - 325720) * scale,
                         "y": map_box["height"] / 2 - (y - 4693440) * scale}
                page.locator("#campus").click(position=click)

                def is_plan(response):
                    return urlsplit(response.url).path == "/walk/plan" and response.ok

                summary = page.locator("#route-summary")
                with page.expect_response(is_plan) as response:
                    page.get_by_role("button", name="Start walking directions").click()
                normal = response.value.json()
                assert normal["status"] == "ROUTE" and normal["gate_names"] == ["Morgan Gate"], normal
                page.wait_for_function("document.querySelector('#arrival img')?.naturalWidth > 0")
                page.screenshot(path=output / "01_controlled_start.png", full_page=True)

                due = datetime.fromisoformat(normal["revalidate_at"]) + timedelta(milliseconds=50)
                assert due < morgan[0].start
                with page.expect_response(is_plan, timeout=10000) as response:
                    app.receive(due, morgan)
                forecast = response.value.json()
                assert forecast["source_status"]["revision"] == normal["source_status"]["revision"]
                assert forecast["status"] == "ROUTE" and forecast["gate_names"] == ["Solomon Gate"], forecast
                assert forecast["door"]["node"] == normal["door"]["node"]
                assert forecast["planned_avoidance"][0]["reason"] == "Maintenance"
                summary.get_by_text("Yard gate changed", exact=False).wait_for()
                summary.get_by_text("Morgan Gate · Maintenance", exact=True).wait_for()
                page.locator("#arrival").get_by_text("Mapped steps on route", exact=False).wait_for()
                page.wait_for_function("document.querySelector('#arrival img')?.naturalWidth > 0")
                page.screenshot(path=output / "02_controlled_gate_detour.png", full_page=True)

                with page.expect_response(is_plan) as response:
                    app.receive(morgan[0].start + timedelta(minutes=2), morgan)
                active = response.value.json()
                assert active["route"] == forecast["route"] and active["gate_avoidance"][0]["reason"] == "Maintenance"
                summary.get_by_text("Morgan Gate · Maintenance", exact=True).wait_for()

                with page.expect_response(is_plan) as response:
                    page.locator("#step-free").check()
                step_free = response.value.json()
                assert step_free["status"] != "ROUTE"
                summary.get_by_text("No verified step-free route", exact=False).wait_for()
                page.screenshot(path=output / "03_controlled_stairs_refusal.png", full_page=True)
                with page.expect_response(is_plan):
                    page.locator("#step-free").uncheck()

                with page.expect_response(is_plan) as response:
                    app.receive(morgan[0].start + timedelta(minutes=3), both)
                double = response.value.json()
                assert double["status"] == "GATE_ACCESS_UNCERTAIN"
                summary.get_by_text("both reviewed Yard gates", exact=False).wait_for()
                page.locator("#walking-steps").wait_for(state="hidden")
                page.screenshot(path=output / "04_controlled_both_gates_closed.png", full_page=True)

                with page.expect_response(is_plan) as response:
                    app.receive(morgan[0].end + timedelta(minutes=1), both)
                resumed = response.value.json()
                assert normal["route"] == resumed["route"] and not errors
                summary.get_by_text("Via Morgan Gate", exact=False).wait_for()
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    record = {"conditions": "Actual app and map; real winter policy; controlled gate inputs and library hours",
              "seconds_before_scheduled_close": (morgan[0].start - due).total_seconds(), "click": click,
              "normal": normal, "forecast": forecast, "active": active, "step_free": step_free,
              "both_closed": double, "resumed": resumed, "page_errors": errors}
    (output / "browser_replay.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Gate changed in browser {record['seconds_before_scheduled_close']:.2f}s before the controlled closure")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalk", "jfk", "connector", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    verify(*(LAUNCH_DIR / getattr(args, name) for name in ("campus", "crosswalk", "jfk", "connector", "output")),
           args.chromium)
