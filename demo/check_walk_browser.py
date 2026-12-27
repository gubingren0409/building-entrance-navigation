"""Verify the live navigation UI with Chromium and save an actual screenshot.

Run with the active localhost server. Playwright is a test dependency only.
"""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8917)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--verify-widener-reference",action="store_true")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{args.port}"
    with sync_playwright() as engine:
        chromium = engine.chromium.launch(executable_path=args.chromium)
        page = chromium.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url+"/walk", wait_until="networkidle")
        page.wait_for_function("document.querySelector('#sources').children.length > 0", timeout=45000)
        assert page.get_by_role("heading", name="Walk to the door.").is_visible()
        assert page.get_by_role("button", name="Start walking directions").is_disabled()
        status = page.request.get(url+"/walk/status").json()
        assert status["timezone"] == "America/New_York"
        canvas = page.locator("#campus")
        size = canvas.bounding_box()
        canvas.click(position={"x": size["width"] * .5, "y": size["height"] * .5})
        assert page.get_by_role("button", name="Start walking directions").is_enabled()
        page.select_option("#identity", "harvard_id")
        with page.expect_response("**/walk/plan") as response:
            page.get_by_role("button", name="Start walking directions").click()
        result = response.value.json()
        assert result["status"], result
        if status["schedule"]["widener"] == "SCHEDULED_CLOSED":
            assert result["status"] == "BUILDING_CLOSED"
            assert page.get_by_text("Library closed", exact=True).is_visible()
        if args.verify_widener_reference:
            arrival = page.locator("#arrival")
            reference = arrival.get_by_role("link", name="giggel · Wikimedia Commons")
            reference.wait_for()
            photo = result.get("door") or result["entrance_reference"]
            assert photo["map_object"] == 1727
            assert reference.get_attribute("href") == photo["photo_source"]
            assert arrival.get_by_role("link", name="CC BY 3.0").get_attribute("href") == "https://creativecommons.org/licenses/by/3.0/"
            page.wait_for_function("document.querySelector('#arrival img').naturalWidth > 0")
        page.locator("#source-box summary").click()
        page.screenshot(path=args.output/"walk-live-desktop.png", full_page=True)
        page.select_option("#destination", "houghton")
        if status["schedule"]["houghton"] == "SCHEDULED_CLOSED":
            page.get_by_text("Entrance reference · Houghton main entrance", exact=True).wait_for()
            page.wait_for_function("!document.querySelector('#arrival img') || document.querySelector('#arrival img').complete")
            page.screenshot(path=args.output/"walk-live-entrance-reference.png", full_page=True)
        if args.verify_widener_reference and status["schedule"]["lamont"] == "SCHEDULED_CLOSED":
            page.select_option("#destination","lamont")
            page.get_by_text("North façade near the Quincy Street entrance.",exact=False).wait_for()
            assert page.get_by_role("link",name="CC BY 4.0").get_attribute("href") == "https://creativecommons.org/licenses/by/4.0/"
            page.wait_for_function("!document.querySelector('#arrival img') || document.querySelector('#arrival img').complete")
            page.screenshot(path=args.output/"walk-lamont-context-reference.png",full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=args.output/"walk-live-mobile.png", full_page=True)
        assert not errors, errors
        (args.output/"walk-live-response.json").write_text(
            json.dumps({"status": status, "plan": result, "page_errors": errors}, indent=2), encoding="utf8"
        )
        print("Live UI checked", result["status"])


if __name__ == "__main__":
    main()
