"""Click the Coop-side map and verify the current Morgan Gate route in Chromium."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk_evidence", type=Path)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--port", type=int, default=8922)
    args = parser.parse_args()
    folder = args.crosswalk_evidence
    receipt = json.loads((folder / "brattle_replay.json").read_bytes())
    x, y = receipt["frames"][0]["result"]["start"]
    url = f"http://127.0.0.1:{args.port}"
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        with page.expect_response("**/walk/map") as mapped:
            page.goto(url + "/walk", wait_until="domcontentloaded")
        displayed = {row[0] for row in mapped.value.json()["features"] if row[1] == "footway"}
        assert {816847830, 945154756, 945154758} <= displayed
        page.wait_for_function("document.querySelector('#sources').children.length > 0")
        page.select_option("#destination", "morgan_gate")
        page.locator("#step-free").uncheck()
        bounds = page.locator("#campus").bounding_box()
        scale = min(bounds["width"] / 438, bounds["height"] / 375)
        click = {"x": bounds["width"] / 2 + (x - 325720) * scale,
                 "y": bounds["height"] / 2 - (y - 4693440) * scale}
        page.locator("#campus").click(position=click)
        with page.expect_response("**/walk/plan") as planned:
            page.get_by_role("button", name="Start walking directions").click()
        result = planned.value.json()
        assert result["status"] == "ROUTE", result.get("reason")
        distance = result["distance_m"]
        assert abs(distance - 285.57) < 1.6, distance
        assert not result["source_status"]["restriction_lines"]
        page.get_by_text(f"{int(distance + .5)} m · about {int(distance / 72 + .5)} min", exact=True).wait_for()
        assert not errors, errors
        page.screenshot(path=folder / "live_brattle_start_to_morgan.png", full_page=True)
        (folder / "live_brattle_browser.json").write_text(json.dumps({
            "result": result, "browser_user_clicked_pixels": click, "input_not_gps": True, "page_errors": errors,
            "scope": "Real mapped paths and the current reviewed gate policy, with no active Brattle closure.",
        }, indent=2), encoding="utf-8")
        print("Browser Morgan Gate route", distance)
        browser.close()


if __name__ == "__main__":
    main()
