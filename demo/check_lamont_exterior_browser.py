"""Check arrival wording and photo at the revised mapped Lamont approach."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


def verify(args):
    campus, output = args.campus.resolve(), args.output.resolve()
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation
    from harvard_notices import NY
    from harvard_terminal_refinement_trial import LAMONT_START

    walk = LiveNavigation(campus_sources=campus)
    clock = datetime.now(NY)
    window = [(clock - timedelta(hours=1), clock + timedelta(hours=1))]
    walk.accept_refresh(({"id": "D01", "status": "FETCHED", "checked_at": clock, "claims": (),
                          "calendar": (clock.date(), {"lamont": window})},))

    class LocalHandler(Handler):
        def walking(self):
            return walk

        def log_message(self, *args):
            pass

    output.mkdir(parents=True, exist_ok=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=args.chromium)
                page = browser.new_page(viewport={"width": 1440, "height": 940}, locale="en-US")
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "lamont")
                page.select_option("#identity", "harvard_id")
                page.check("#step-free")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                factor = min(box["width"] / 438, box["height"] / 375)
                x, y = LAMONT_START
                canvas.click(position={"x": box["width"] / 2 + (x - 325720) * factor,
                                       "y": box["height"] / 2 - (y - 4693440) * factor})
                with page.expect_response("**/walk/plan") as route:
                    page.locator("#navigate").click()
                actual = route.value.json()
                assert actual["status"] == "ROUTE" and actual["door"]["node"] == 1735, actual
                assert actual["arrival_scope"] == "entrance_approach" and .28 < actual["door_gap_m"] < .31
                assert actual["permission_verified_at_site"] is False and not errors
                page.locator("#arrival").get_by_text("stops 0.3 m from the door", exact=False).wait_for()
                wide = page.locator('#arrival > img[src$="lamont-quincy-facade.jpg"]')
                wide.wait_for()
                assert wide.evaluate("img => img.decode().then(() => img.naturalWidth)") == 960
                details = page.locator("#arrival details")
                assert not details.evaluate("el => el.open")
                detail_image = details.locator('img[src$="lamont-quincy-2012.jpg"]')
                assert not detail_image.is_visible()
                details.locator("summary").press("Enter")
                detail_image.wait_for()
                assert detail_image.evaluate("img => img.decode().then(() => img.naturalWidth)") == 960
                assert details.get_by_text("February 2012", exact=False).is_visible()
                assert details.get_by_role("link", name="John Phelan", exact=False).get_attribute("href") == (
                    "https://commons.wikimedia.org/wiki/File:Lamont_Library,_Cambridge_MA.jpg"
                )
                assert details.get_by_role("link", name="CC BY-SA 3.0").get_attribute("href") == (
                    "https://creativecommons.org/licenses/by-sa/3.0/"
                )
                photo = page.request.get(detail_image.evaluate("img => img.src"))
                assert photo.ok and photo.headers["content-type"] == "image/jpeg"
                photo_hash = sha256(photo.body()).hexdigest()
                assert photo_hash == "5f89c56c1371c773cbbb8edf6cf2cc95da0b2de7621d8cde1e555009e77e8977"
                assert not errors
                page.evaluate("""() => {
                    const tag = document.createElement('aside');
                    tag.textContent = 'Controlled library hours · Real map and photos';
                    tag.style.cssText = 'position:fixed;bottom:10px;right:10px;background:#24342c;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px;z-index:9999';
                    document.body.append(tag);
                    document.querySelector('#arrival').scrollIntoView({block: 'start'});
                }""")
                page.screenshot(path=output / "lamont_exterior_approach.png")
                browser.close()
        finally:
            server.shutdown()
    (output / "receipt.json").write_text(json.dumps({"route": actual, "calendar_is_controlled": True,
                                                    "photo_decoded_in_browser": True,
                                                    "detail_photo_sha256": photo_hash,
                                                    "detail_opened_with_keyboard": True, "browser_errors": errors},
                                                   indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", required=True)
    verify(parser.parse_args())
