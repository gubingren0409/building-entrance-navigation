"""Check the currently reviewed Yard restriction and a separate controlled update."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from start import Handler, LiveNavigation, ThreadingHTTPServer
from harvard_yard_policy import DEFAULT_POLICY


STREET_NODE = 8729088294


def replace_review(path, data):
    staging = path.with_suffix(".next")
    staging.write_bytes(data)
    staging.replace(path)


def is_plan(response):
    return urlsplit(response.url).path == "/walk/plan" and response.ok


def verify(args):
    args.output.mkdir(parents=True, exist_ok=False)
    official = DEFAULT_POLICY.read_bytes()
    with TemporaryDirectory() as temp:
        review = Path(temp) / "yard-review.json"
        replace_review(review, official)
        navigation = LiveNavigation(campus_sources=args.campus_sources, crosswalk_network=args.crosswalks,
                                    jfk_network=args.jfk, yard_connector=args.yard_connector, yard_review_path=review)

        class LocalHandler(Handler):
            def walking(self):
                return navigation

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=args.chromium)
                    page = browser.new_page(viewport={"width": 1410, "height": 900}, locale="en-US")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                    page.locator("#source-box summary").click()
                    alternate = page.get_by_role("button", name="Find an alternative to Dexter Gate")
                    alternate.wait_for()
                    page.select_option("#identity", "visitor")
                    canvas = page.locator("#campus")
                    bounds = canvas.bounding_box()
                    x, y = navigation.nav.graph.positions[STREET_NODE]
                    scale = min(bounds["width"] / 438, bounds["height"] / 375)
                    canvas.click(position={"x": bounds["width"] / 2 + (x - 325720) * scale,
                                           "y": bounds["height"] / 2 - (y - 4693440) * scale})
                    with page.expect_response(is_plan) as initial:
                        alternate.click()
                    approved = initial.value.json()
                    request = initial.value.request.post_data_json
                    assert request["building"] == "yard_entry" and request["preferred_yard_gate"] == "dexter_gate"
                    assert approved["status"] == "ROUTE" and approved["gate_names"] == ["Morgan Gate"], approved
                    assert approved["gate_selection"]["policy_restriction"]["scope"] == "entry_only"
                    page.locator("#route-summary").get_by_text(
                        "Dexter Gate is outside the posted winter entry list", exact=False).wait_for()
                    assert "through" in page.locator("#dexter-status").text_content()
                    page.get_by_text("Morgan Gate · Yard-side junction", exact=True).wait_for()
                    page.screenshot(path=args.output / "winter_dexter_alternative.png", full_page=True)

                    now = datetime.fromisoformat(approved["source_status"]["evaluated_at"])
                    matched = {gate: navigation.plan({**request, "building": gate}, now=now)
                               for gate in ("morgan_gate", "solomon_gate")}
                    assert approved["route"] == json.loads(json.dumps(matched["morgan_gate"]["route"]))
                    assert approved["distance_m"] == matched["morgan_gate"]["distance_m"] < matched["solomon_gate"]["distance_m"]

                    controlled = json.loads(official)
                    controlled["id"] += "_CONTROLLED_WITHHOLD_MORGAN"
                    controlled["permitted_entry_gates"].remove("Widener")
                    controlled["status_basis"] = "Controlled browser regression only. Real policy remains in the repository."
                    with page.expect_response(is_plan, timeout=10000) as changed:
                        changed_at = perf_counter()
                        replace_review(review, json.dumps(controlled).encode())
                    fallback = changed.value.json()
                    elapsed = perf_counter() - changed_at
                    page.get_by_text("Solomon Gate · Yard-side threshold", exact=True).wait_for()
                    assert fallback["status"] == "ROUTE" and fallback["gate_names"] == ["Solomon Gate"], fallback
                    assert fallback["source_status"]["yard_access"]["id"].endswith("_CONTROLLED_WITHHOLD_MORGAN")
                    assert fallback["source_status"]["revision"] != approved["source_status"]["revision"]
                    assert fallback["distance_m"] == matched["solomon_gate"]["distance_m"]

                    with page.expect_response(is_plan, timeout=10000) as restored:
                        replace_review(review, official)
                    recovered = restored.value.json()
                    assert recovered["status"] == "ROUTE" and recovered["route"] == approved["route"], recovered
                    assert recovered["source_status"]["yard_access"]["review_sha256"] == sha256(official).hexdigest()
                    assert not errors, errors
                    browser.close()
            finally:
                server.shutdown()
    return {"street_node": STREET_NODE, "request": request, "actual_posted_schedule": approved,
            "matched_fixed_gate_requests": matched, "controlled_policy_change": fallback,
            "controlled_change_to_response_seconds": elapsed, "recovered_posted_schedule": recovered,
            "physical_access_observed": False, "browser_errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("campus_sources", "crosswalks", "jfk", "yard_connector", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--chromium", required=True)
    args = parser.parse_args()
    result = verify(args)
    (args.output / "receipt.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    for key in ("actual_posted_schedule", "controlled_policy_change", "recovered_posted_schedule"):
        route = result[key]
        print(key, route["gate_names"], round(route["distance_m"], 3), route["source_status"]["evaluated_at"])
