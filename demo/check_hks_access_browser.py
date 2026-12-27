"""Replay a live official HKS policy over the source-native campus walkway."""

import argparse
from datetime import datetime
from hashlib import sha256
from html import escape
from pathlib import Path
import json
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright


def run(evidence, campus, output, chromium, hks_campus=None, policy_snapshot=None):
    from start import Handler, ThreadingHTTPServer
    from harvard_hks_access import HKS_POLICY_ID, HKS_POLICY_URL, WEXNER
    from harvard_live import check_source
    from harvard_memorial_coverage_trial import current_navigation
    from harvard_notices import NY
    from harvard_sources import PageText

    output.mkdir(parents=True, exist_ok=False)
    live = current_navigation(evidence, campus=campus, hks_campus=hks_campus or evidence / "stage79_hks_compound",
                              notice_state_path=output / "test-notices.sqlite3")
    source = dict(id=HKS_POLICY_ID, url=HKS_POLICY_URL, title="HKS building access")
    row = check_source(source)
    assert row["status"] == "FETCHED", row.get("error")
    live.accept_refresh((row,))
    start = live.hks_approach.points[0]
    query = dict(x=start[0], y=start[1], building=WEXNER, identity="harvard_id", step_free=False)
    route = live.plan(query)
    assert route["status"] == "ROUTE", (route["status"], route.get("reason"), route.get("hks_access"))
    assert abs(route["distance_m"] - 119.4072843213) < 0.001
    assert route["door"]["node"] == 1808 and route["route"][-1] == route["door"]["point"]
    assert route["permission_verified_at_site"] is False
    assert route["hks_access"]["alternative"]["status"] == "PUBLISHED_HUID_WINDOW"
    assert len(route["hks_access"]["restrictions"]) == 2
    assert [claim["map_object"] for claim in route["hks_access"]["restrictions"]] == [1773, 1758]
    old_pin = live.nav.graph.positions[7628615186]
    rejected_seam = live.plan(dict(query, x=old_pin[0], y=old_pin[1]))
    assert rejected_seam["status"] == "UNKNOWN_START"
    rejected_steps = live.plan(dict(query, step_free=True))
    assert rejected_steps["status"] == "UNKNOWN_CONNECTION"
    rejected_identity = live.plan(dict(query, identity="unknown"))
    assert rejected_identity["status"] == "GATE_ACCESS_UNCERTAIN"

    # Clock controls keep the body unchanged and vary the successful review timestamp.
    for name, time in (("before_huid_window", datetime(2026, 12, 26, 6, 58, tzinfo=NY)),
                       ("arrival_after_closing", datetime(2026, 12, 26, 22, 59, tzinfo=NY)),
                       ("after_published_dates", datetime(2027, 1, 25, 8, 0, tzinfo=NY))):
        live.rows = (dict(row, checked_at=time),)
        result = live.plan(query, now=time)
        assert result["status"] == "GATE_ACCESS_UNCERTAIN" and "route" not in result, name
    live.rows = (dict(row, status="UNAVAILABLE"),)
    unreachable_policy = live.plan(query)
    assert unreachable_policy["status"] == "NOTICE_REFRESH_PENDING"
    live.rows = (row,)
    conflicting = None
    if policy_snapshot:
        raw = policy_snapshot.read_bytes()
        assert sha256(raw).hexdigest() == row["hash"], "The live publisher body differs from the controlled test's source"
        parsed = PageText()
        parsed.feed(raw.decode("utf-8"))
        lines = parsed.text().splitlines()
        alternate = next(i for i, line in enumerate(lines) if line.startswith("Wexner Courtyard Entrance:"))
        original = lines[alternate]
        updated = original.replace("11:00 PM", "5:00 PM")
        assert updated != original, "The recorded HUID close changed"
        lines.insert(alternate + 1, updated)
        body = "".join(f"<p>{escape(line)}</p>" for line in lines).encode()
        with patch("harvard_live.fetch_source_html", return_value=(body, "utf-8", "controlled_policy_conflict")):
            conflicting = check_source(source)
        assert conflicting["status"] == "UNAVAILABLE" and "conflicting" in conflicting["error"], conflicting
        assert "hks_access" not in conflicting

    class LocalHandler(Handler):
        def walking(self):
            return live

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1420, "height": 1000}, locale="en-US")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.locator("#hks-map").click()
                page.select_option("#destination", WEXNER)
                page.select_option("#identity", "harvard_id")
                page.uncheck("#step-free")
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                xs, ys = zip(*live.hks_approach.focus)
                center = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
                units = min(box["width"] / (max(xs) - min(xs) + 62),
                            box["height"] / (max(ys) - min(ys) + 62),
                            5 * min(box["width"] / 438, box["height"] / 375))

                def choose_origin(point=start):
                    page.locator("#hks-map").click()
                    canvas.click(position={"x": box["width"] / 2 + (point[0] - center[0]) * units,
                                           "y": box["height"] / 2 - (point[1] - center[1]) * units})

                choose_origin()
                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                huid = response.value.json()
                assert huid["status"] == "ROUTE" and huid["door"]["node"] == 1808, huid
                page.get_by_text("Harvard’s winter policy closes Belfer and Taubman", exact=False).wait_for()
                page.locator("#arrival").get_by_text("Wexner south courtyard door").wait_for()
                page.screenshot(path=output / "hks_huid_now.png")

                # Change only the stated profile. The active service recalculates the access conditions.
                with page.expect_response("**/walk/plan", timeout=10000) as response:
                    page.select_option("#identity", "visitor")
                visitor = response.value.json()
                assert visitor["status"] == "ROUTE" and visitor["door"]["node"] == 1808
                assert visitor["route"] == huid["route"]
                assert visitor["hks_access"]["alternative"]["status"] == "CHECK_IN_REQUIRED"
                page.get_by_text("Show a photo ID to Security", exact=False).wait_for()
                page.get_by_text("confirm visitor hours", exact=False).wait_for()
                page.screenshot(path=output / "hks_visitor_now.png")
                moved_point = live.hks_approach.points[len(live.hks_approach.points) // 2]
                with page.expect_response("**/walk/plan", timeout=10000) as response:
                    choose_origin(moved_point)
                moved = response.value.json()
                assert moved["status"] == "ROUTE" and moved["door"]["node"] == 1808
                assert 0 < moved["distance_m"] < visitor["distance_m"]
                page.get_by_text("HKS building access policy", exact=True).wait_for()
                page.screenshot(path=output / "hks_position_updated.png")
                assert moved["source_status"]["notice_refresh_pending"], "Yard refresh must remain independent"

                # Exercise the normal source update, with the unrelated Yard refresh still pending.
                rejected_update = conflicting or dict(row, status="UNAVAILABLE")
                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    live.accept_refresh((rejected_update,))
                withdrawn = response.value.json()
                assert withdrawn["status"] == "NOTICE_REFRESH_PENDING" and "route" not in withdrawn
                page.get_by_text("Waiting for the current Harvard Kennedy School entrance notice", exact=False).wait_for()
                if conflicting:
                    page.evaluate("""() => {
                        const banner = document.createElement('aside');
                        banner.id = 'control-provenance';
                        banner.textContent = 'Controlled conflicting policy text · Real map';
                        banner.style.cssText = 'position:fixed;bottom:12px;right:12px;z-index:1000;background:#24342c;color:white;'
                            + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px';
                        document.body.append(banner);
                    }""")
                page.screenshot(path=output / "hks_source_failure_control.png")
                fresh = check_source(source)
                assert fresh["status"] == "FETCHED" and fresh["hash"] == row["hash"], fresh.get("error")
                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    live.accept_refresh((fresh,))
                restored = response.value.json()
                assert restored["status"] == "ROUTE" and restored["route"] == moved["route"]
                assert restored["source_status"]["revision"] == withdrawn["source_status"]["revision"]
                assert (restored["source_status"]["route_revisions"][WEXNER]
                        != withdrawn["source_status"]["route_revisions"][WEXNER])
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()

    report = {
        "official_current_fetch": {key: row[key] for key in ("id", "url", "hash", "status")},
        "checked_at": row["checked_at"].isoformat(),
        "exact_source_origin": route, "browser_HUID": huid, "browser_visitor": visitor, "browser_moved": moved,
        "controlled_browser_source_failure": withdrawn, "controlled_browser_source_restoration": restored,
        "controlled_policy_parser_conflict": {key: conflicting[key] for key in ("url", "status", "error")}
        if conflicting else None,
        "OSM_pin_rejected": rejected_seam["status"], "step_free_rejected": rejected_steps["status"],
        "unknown_identity_rejected": rejected_identity["status"],
        "unavailable_policy_rejected": unreachable_policy["status"],
        "controlled_time_cases": ["before_huid_window", "arrival_after_closing", "after_published_dates"],
        "field_passage_observed": False, "physical_door_photo_verified": False,
    }
    (output / "receipt.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("HKS actual publisher policy:", row["checked_at"].isoformat(), "routes",
          huid["distance_m"], visitor["distance_m"], moved["distance_m"])
    print("HKS OSM seam refusal:", rejected_seam["status"], "target:", huid["door"]["node"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--campus", type=Path)
    parser.add_argument("--hks-campus", type=Path, help="Directory with separately restored official HKS geometry")
    parser.add_argument("--policy-snapshot", type=Path, help="Use the current policy bytes to construct a controlled conflicting revision")
    parser.add_argument("--chromium", required=True)
    args = parser.parse_args()
    run(args.evidence.resolve(), args.campus.resolve() if args.campus else None,
        args.output.resolve(), args.chromium, args.hks_campus.resolve() if args.hks_campus else None,
        args.policy_snapshot.resolve() if args.policy_snapshot else None)
