"""Exercise the real walking UI against labeled, controlled Widener conditions."""
import argparse
import json
from datetime import timedelta
from pathlib import Path
from threading import Lock, Thread
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--chromium",type=Path)
    args = parser.parse_args()
    campus, out = args.campus.resolve(), args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    # The legacy entry point changes cwd. Resolve all evidence paths first.
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation, locally_applicable_claims
    from harvard_widener_check import CLOCK, set_calendar

    class TestClock(type(CLOCK)):
        @classmethod
        def now(cls, zone):
            return CLOCK.astimezone(zone)

    live = LiveNavigation(campus_sources=campus)
    server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    server.walk = live
    server.walk_lock = Lock()
    x, y = live.surveyed.graph.positions[live.surveyed.morgan_threshold]
    duration = [(CLOCK-timedelta(hours=1),CLOCK+timedelta(hours=1))]
    set_calendar(live,CLOCK,periods=duration)
    url = f"http://127.0.0.1:{server.server_port}/walk"
    closure_text = "Widener Library's main entrance will close on December 25, 2026 for renovations."
    claims = locally_applicable_claims(closure_text,"https://library.harvard.edu/",CLOCK)
    assert len(claims)==1 and claims[0].key=="widener:door:main" and claims[0].active(CLOCK)

    with patch("harvard_live.datetime",TestClock):
        worker = Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=str(args.chromium) if args.chromium else None)
                page = browser.new_page(viewport={"width":1440,"height":920},device_scale_factor=1)
                page.goto(url,wait_until="networkidle")
                page.evaluate("""() => {
                    const note = document.createElement("p");
                    note.textContent = "Controlled experiment · injected hours and a Widener main entrance closure";
                    note.style = "background:#783d29;color:white;margin:0;padding:8px 18px;font:600 14px system-ui;position:fixed;z-index:10;bottom:0;left:0;right:0";
                    document.body.append(note);
                }""")
                page.select_option("#destination","widener")
                page.select_option("#identity","harvard_id")
                canvas = page.locator("#campus")
                view = canvas.bounding_box()
                factor = min(view["width"]/438,view["height"]/375)
                canvas.click(position={"x":view["width"]/2+(x-325720)*factor,
                                       "y":view["height"]/2-(y-4693440)*factor})
                with page.expect_response("**/walk/plan") as first:
                    page.click("#navigate")
                before = first.value.json()
                assert before["status"]=="ROUTE" and before["door"]["node"]==8723387673
                page.get_by_text("Widener main entrance",exact=True).wait_for()
                page.screenshot(path=out/"01_north_main.png",full_page=True)
                with page.expect_response("**/walk/plan",timeout=15000) as next_response:
                    t0 = perf_counter()
                    set_calendar(live,CLOCK,periods=duration,claims=claims)
                after = next_response.value.json()
                response_ms = 1000*(perf_counter()-t0)
                assert next_response.value.request.post_data_json["preferred_door"]==8723387673
                assert after["status"]=="ROUTE" and after["door"]["node"]==1727
                page.get_by_text("Widener Massachusetts Avenue automatic entrance",exact=True).wait_for()
                assert page.get_by_text("Widener north entrance · Entrance renovation",exact=True).is_visible()
                assert page.get_by_text("Entrance changed",exact=False).is_visible()
                page.screenshot(path=out/"02_mass_ave.png",full_page=True)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)

    result = {"scope":"Controlled experiment. Calendar, closure notice, clock and user click are test inputs.",
              "tested_text":closure_text,"route_response_ms":response_ms,"before":before,"after":after}
    (out/"receipt.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(before["distance_m"],after["distance_m"],after["door_gap_m"])


if __name__ == "__main__":
    main()
