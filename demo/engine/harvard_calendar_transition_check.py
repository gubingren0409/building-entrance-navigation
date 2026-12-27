"""Recompute observed LibCal rows and the matched long versus short ETA case."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from harvard_library_hours import PublishedHours, calendar_today, posted_calendar
from harvard_live import LiveNavigation
from harvard_notices import NY


def evaluate(campus, crosswalk, jfk, html, receipt):
    raw = html.read_bytes()
    evidence = json.loads(receipt.read_bytes())
    if sha256(raw).hexdigest() != evidence["sha256"] or evidence["url"] != "https://libcal.library.harvard.edu/hours/":
        raise ValueError("The observed official calendar bytes were changed")
    fetched = datetime.fromisoformat(evidence["utc"])
    text = raw.decode("utf-8")
    duration = {"today_ms": [], "dated_ms": []}
    for repeat in range(6):
        for method in (("today_ms", "dated_ms") if repeat % 2 == 0 else ("dated_ms", "today_ms")):
            started = perf_counter_ns()
            if method == "dated_ms":
                (marked, current), dates = posted_calendar(text, fetched)
            else:
                calendar_today(text, fetched)
            duration[method].append((perf_counter_ns() - started) / 1e6)
    published = PublishedHours.from_row({"checked_at": fetched, "calendar": (marked, current), "calendar_days": dates})
    opening = {building: published.next_open(building, fetched).isoformat() for building in current}

    app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk)
    now = datetime(2026, 12, 25, 16, 50, tzinfo=NY)
    close = now + timedelta(minutes=10)
    cal = {"id": "D01", "status": "FETCHED", "checked_at": now, "url": evidence["url"], "claims": [],
           "calendar": (now.date(), {"houghton": [(now - timedelta(hours=1), close)]})}
    app.accept_refresh((cal,))

    def plan(position):
        return app.plan({"x": position[0], "y": position[1], "building": "houghton", "identity": "visitor",
                         "step_free": False}, now=now)

    long = plan(app.nav.graph.positions[7628615195])
    short = plan(app.surveyed.graph.positions[app.surveyed.yard_threshold])
    assert long["status"] == "ARRIVAL_AFTER_CLOSE" and long["calendar_closed_at"] == close.isoformat(), long
    assert short["status"] == "ROUTE" and short["door"]["node"] == 1736, short
    assert datetime.fromisoformat(short["arrival_estimate_local"]) < close < datetime.fromisoformat(long["arrival_estimate_local"])
    return {"publisher_observation": evidence, "published_next_opening_eastern": opening,
            "validated_calendar_days": len(dates), "parser_cpu_elapsed_ms": duration,
            "median_parser_elapsed_ms": {name: median(cost) for name, cost in duration.items()},
            "route_control": "Real surveyed paths, published winter Yard policy, controlled clock and 17:00 library closing.",
            "long_approach": long, "short_approach": short}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalk", "jfk", "html", "receipt", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    report = evaluate(args.campus, args.crosswalk, args.jfk, args.html, args.receipt)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(report["published_next_opening_eastern"], report["long_approach"]["status"], report["short_approach"]["status"],
          report["median_parser_elapsed_ms"])
