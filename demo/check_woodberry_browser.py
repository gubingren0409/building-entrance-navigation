"""Exercise Woodberry visitor navigation against authentic Harvard publications."""

import argparse
from datetime import datetime, timedelta
import json
from math import dist, fsum
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright


def run(campus, output, chromium, snapshots=None):
    campus = campus.resolve()
    output = output.resolve()
    snapshots = snapshots.resolve() if snapshots else None
    from start import Handler, ThreadingHTTPServer
    from harvard_live import LiveNavigation, HOURS_URL, check_source, locally_applicable_claims
    from harvard_navigation import LAMONT_AUTOMATIC
    from harvard_notices import NY
    from harvard_terminal_refinement_trial import LAMONT_START
    from harvard_woodberry import WOODBERRY, WOODBERRY_SOURCE_ID, WOODBERRY_URL

    def capture(id_, url, name):
        source = {"id": id_, "url": url}
        if snapshots is None:
            row = check_source(source)
        else:
            with patch("harvard_live.fetch_source_html", return_value=(
                (snapshots / name).read_bytes(), "utf8", "retained_publisher_bytes"
            )):
                row = check_source(source)
        assert row["status"] == "FETCHED", row
        return row

    output.mkdir(parents=True, exist_ok=False)
    calendar = capture("D01", HOURS_URL, "calendar.html")
    access = capture(WOODBERRY_SOURCE_ID, WOODBERRY_URL, "access.html")
    audit = {name: {key: row[key].isoformat() if key == "checked_at" else row[key]
                    for key in ("url", "hash", "checked_at", "status")}
             for name, row in (("calendar", calendar), ("access", access))}
    first_read = max(row["checked_at"] for row in (calendar, access))
    opened = datetime(2027, 1, 25, 11, tzinfo=NY)
    x, y = LAMONT_START
    query = {"x": x, "y": y, "building": "lamont", "identity": "visitor", "step_free": True}
    visiting_room = {**query, "visit_service": WOODBERRY}

    class ObservedNavigation(LiveNavigation):
        clock = first_read

        def plan(self, data, *, now=None):
            return super().plan(data, now=now or self.clock)

        def snapshot(self, now=None, **kwargs):
            return super().snapshot(now or self.clock, **kwargs)

    live = ObservedNavigation(campus_sources=campus)

    def state_at(instant, *, evidence=access, extra=()):
        live.clock = instant
        live.accept_refresh(({**calendar, "checked_at": instant},
                             {**evidence, "checked_at": instant}, *extra))

    live.accept_refresh((calendar, access))
    actual = live.plan(visiting_room)
    actual_status = actual["source_status"][WOODBERRY]["schedule"]
    if actual_status == "SCHEDULED_CLOSED":
        assert actual["status"] in {"BUILDING_CLOSED", "SERVICE_CLOSED"} and "route" not in actual
    gap = datetime(2027, 1, 4, 11, tzinfo=NY)
    state_at(gap)
    unscheduled = live.plan(visiting_room)
    assert unscheduled["source_status"]["schedule"]["lamont"] == "SCHEDULED_OPEN"
    assert unscheduled["source_status"][WOODBERRY]["schedule"] == "UNKNOWN"
    assert unscheduled["status"] == "SERVICE_ACCESS_UNCONFIRMED" and "route" not in unscheduled

    state_at(opened)
    ordinary = live.plan(query)
    permitted = live.plan(visiting_room)
    assert ordinary["status"] == "ENTRANCE_UNAVAILABLE" and "route" not in ordinary
    assert permitted["status"] == "ROUTE" and permitted["door"]["node"] == LAMONT_AUTOMATIC, permitted
    assert permitted["arrival_scope"] == "entrance_approach" and not permitted["permission_verified_at_site"]
    assert not permitted["visit_service"]["interior_access_granted"] and not permitted["gate_legs"]
    length = fsum(dist(a, b) for a, b in zip(permitted["route"], permitted["route"][1:]))
    assert abs(length - permitted["distance_m"]) < 1e-4
    assert live.plan({**visiting_room, "identity": "unknown"})["status"] == "SERVICE_ACCESS_UNCONFIRMED"

    room_cutoff = opened.replace(hour=22)
    state_at(room_cutoff - timedelta(seconds=8))
    too_late = live.plan(visiting_room)
    assert too_late["status"] == "ARRIVAL_AFTER_CLOSE" and "route" not in too_late
    assert "Woodberry" in too_late["reason"]

    state_at(datetime(2027, 1, 30, 13, tzinfo=NY))
    closed_room = live.plan(visiting_room)
    assert closed_room["source_status"]["schedule"]["lamont"] == "SCHEDULED_OPEN"
    assert closed_room["status"] == "SERVICE_CLOSED" and "route" not in closed_room

    # The Lamont entrance-only notice below is an explicitly controlled input.
    door_url = "https://library.harvard.edu/libraries/lamont/accessibility"
    closure = ("January 25, 2027.\nLamont Library's Quincy Street automatic door will be closed "
               "from 10 a.m. to 2 p.m. on January 25, 2027 for maintenance.\n"
               "Use the Lamont Library's Quincy Street standard door instead.")
    notice = {"id": "WOODBERRY_DOOR_CONTROL", "url": door_url, "status": "FETCHED", "checked_at": opened,
              "claims": locally_applicable_claims(closure, door_url, opened)}
    assert any(c.key == "lamont:door:automatic" and c.active(opened) for c in notice["claims"])
    live = ObservedNavigation(campus_sources=campus)
    state_at(opened, extra=(notice,))
    door_restricted = live.plan(visiting_room)
    assert door_restricted["status"] == "ENTRANCE_UNAVAILABLE" and "route" not in door_restricted

    # Use a separate service instance for the three-step browser test.
    live = ObservedNavigation(campus_sources=campus)
    live.accept_refresh((calendar, access))

    class LocalHandler(Handler):
        def walking(self):
            return live

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium)
                page = browser.new_page(viewport={"width": 1410, "height": 1040}, locale="en-US")
                browser_errors = []
                page.on("pageerror", lambda exc: browser_errors.append(str(exc)))
                page.goto(f"http://127.0.0.1:{server.server_port}/walk", wait_until="domcontentloaded")
                page.select_option("#destination", "lamont")
                page.select_option("#identity", "visitor")
                page.locator("#lamont-purpose").wait_for()
                page.select_option("#lamont-visit", WOODBERRY)
                canvas = page.locator("#campus")
                box = canvas.bounding_box()
                scale = min(box["width"] / 438, box["height"] / 375)
                canvas.click(position={"x": box["width"] / 2 + (x - 325720) * scale,
                                       "y": box["height"] / 2 - (y - 4693440) * scale})
                with page.expect_response("**/walk/plan") as response:
                    page.locator("#navigate").click()
                browser_actual = response.value.json()
                assert browser_actual["status"] == actual["status"], browser_actual
                if actual_status == "SCHEDULED_CLOSED":
                    page.get_by_text(actual["reason"], exact=True).wait_for()
                    page.screenshot(path=output / "woodberry_actual_calendar.png")

                page.evaluate("""() => {
                    const tag = document.createElement('aside');
                    tag.textContent = 'Controlled Jan 25 clock · Official schedule and visitor policy';
                    tag.style.cssText = 'position:fixed;bottom:10px;right:12px;z-index:1000;background:#24342c;color:white;'
                        + 'font:600 12px system-ui;padding:8px 12px;border-radius:4px';
                    document.body.append(tag);
                }""")
                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    state_at(opened)
                browser_room = response.value.json()
                assert browser_room["status"] == "ROUTE" and browser_room["door"]["node"] == LAMONT_AUTOMATIC
                page.get_by_role("link", name="Woodberry visitor instructions").wait_for()
                page.locator("#arrival > img").wait_for()
                assert page.locator("#arrival > img").evaluate("img => img.decode().then(() => img.naturalWidth)") == 960
                page.screenshot(path=output / "woodberry_exterior_approach.png")

                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    state_at(opened + timedelta(seconds=1), evidence={**access, "status": "UNAVAILABLE"})
                withdrawn = response.value.json()
                assert withdrawn["status"] == "SERVICE_ACCESS_UNCONFIRMED" and "route" not in withdrawn
                page.get_by_text("Poetry Room access unconfirmed", exact=True).wait_for()
                page.screenshot(path=output / "woodberry_policy_unavailable.png")

                with page.expect_response("**/walk/plan", timeout=12000) as response:
                    state_at(opened + timedelta(seconds=2), evidence=capture(WOODBERRY_SOURCE_ID, WOODBERRY_URL, "access.html"))
                restored = response.value.json()
                assert restored["status"] == "ROUTE" and restored["route"] == browser_room["route"]
                assert not browser_errors, browser_errors
                browser.close()
        finally:
            server.shutdown()

    report = {"publisher_evidence": audit, "publisher_bytes_replayed": snapshots is not None,
              "actual_clock": actual, "browser_actual_clock": browser_actual,
              "controlled_calendar_cases": {"room_unposted": unscheduled,
                  "building_open_room_closed": closed_room, "arrival_after_room_hours": too_late},
              "matched_general_lamont_vs_service": {"ordinary_visitor": ordinary, "woodberry_visitor": permitted},
              "controlled_entrance_restriction": {"text": closure, "route_result": door_restricted},
              "browser_controlled_clock": {"arrival": browser_room, "withdrawn": withdrawn, "restored": restored}}
    (output / "receipt.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print("Woodberry", actual["status"], unscheduled["status"], permitted["distance_m"], too_late["status"],
          door_restricted["status"], withdrawn["status"], restored["status"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--campus", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--chromium", required=True)
    cli.add_argument("--snapshots", type=Path, help="Use retained official calendar.html and access.html instead of live fetches")
    run(**vars(cli.parse_args()))
