"""Run the same historical-road and controlled-door requests on either build."""
import argparse
from dataclasses import replace
from datetime import datetime, time, timedelta
import json
from pathlib import Path
from time import perf_counter_ns


def run(project, campus, crosswalk, *, parse_door_time=False, repeats=0):
    import sys

    sys.path.insert(0, str(project / "demo" / "engine"))
    from harvard_brattle_replay import load_notice
    from harvard_live import LiveNavigation, locally_applicable_claims
    from harvard_notices import NY, at

    app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk / "brattle_reviewed_osm.json")
    source = json.loads((crosswalk / "e06_receipt.json").read_bytes())
    brattle = load_notice(crosswalk, source)
    day = brattle.start.date()
    winter = app.yard_policy
    archived_policy = replace(winter, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                              public_from=day, public_through=day, observed=day,
                              data={**winter.data, "status_basis": "Controlled Yard access for the historical replay."})

    def observe(stamp, claims, url):
        hours = [(at(stamp.date(), time(6)), at(stamp.date(), time(23)))]
        app.accept_refresh(({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
                             "checked_at": stamp, "claims": [], "calendar": (stamp.date(), {"widener": hours})},
                            {"id": "published-route-study", "url": url, "status": "FETCHED",
                             "checked_at": stamp, "claims": claims}))

    latency_ms = {}

    def request(point, when, preferred=None):
        query = {"x": point[0], "y": point[1], "building": "widener", "identity": "harvard_id", "step_free": False}
        if preferred:
            query["preferred_door"] = preferred
        result = app.plan(query, now=when)
        if repeats:
            samples = []
            for _ in range(repeats):
                t0 = perf_counter_ns()
                json.dumps(app.plan(query, now=when), allow_nan=False)
                samples.append((perf_counter_ns() - t0) / 1e6)
            latency_ms[when.isoformat()] = samples
        return result

    app.yard_review.load = lambda: archived_policy
    street = app.nav.graph.positions[7628615011]
    early = brattle.start - timedelta(minutes=10)
    observe(early, [brattle], source["url"])
    initial = request(street, early)
    assert initial["status"] == "ROUTE" and "revalidate_at" in initial
    after_cutoff = datetime.fromisoformat(initial["revalidate_at"]) + timedelta(milliseconds=50)
    assert after_cutoff < brattle.start
    observe(after_cutoff, [brattle], source["url"])
    future = request(street, after_cutoff, initial["door"]["node"])
    active_time = brattle.start + timedelta(minutes=2)
    observe(active_time, [brattle], source["url"])
    active = request(street, active_time, initial["door"]["node"])

    # Use the existing Widener regression's native-graph origin for this arm.
    app = LiveNavigation(campus_sources=campus)
    inside = app.surveyed.graph.positions[app.surveyed.morgan_threshold]
    before_door_limit = datetime(2026, 12, 25, 15, 55, tzinfo=NY)
    during_door_limit = before_door_limit + timedelta(minutes=5)
    publisher = "https://library.harvard.edu/"
    text = "Widener Library's main entrance will close on December 25, 2026 from 4:02 p.m. to 5 p.m. for maintenance."
    parsed, = locally_applicable_claims(text, publisher, before_door_limit)
    # Keep exact controlled time inputs identical for the route-only before/after comparison.
    main = parsed if parse_door_time else replace(parsed, start=at(before_door_limit.date(), time(16, 2)),
                                                  end=at(before_door_limit.date(), time(17)), precision="minute",
                                                  reason="Maintenance")
    assert main.key == "widener:door:main"
    assert (main.start, main.end) == (at(before_door_limit.date(), time(16, 2)), at(before_door_limit.date(), time(17)))
    observe(before_door_limit, [main], publisher)
    door_earlier = request(inside, before_door_limit)
    assert door_earlier["status"] == "ROUTE" and door_earlier["door"]["node"] == 8723387673, (
        door_earlier["status"], door_earlier.get("door"), door_earlier["source_status"]["upcoming"])
    observe(during_door_limit, [main], publisher)
    door_soon = request(inside, during_door_limit, door_earlier["door"]["node"])
    both = [main, replace(main, key="widener:door:mass_ave", start=during_door_limit)]
    observe(during_door_limit + timedelta(seconds=1), both, publisher)
    door_both = request(inside, during_door_limit + timedelta(seconds=1), door_earlier["door"]["node"])
    return {"road": {"conditions": "Historical official Brattle notice and mapped route, controlled clock and Yard/library access",
                     "earlier": initial, "after_departure_cutoff": future, "active_reference": active,
                     "after_cutoff_query": after_cutoff.isoformat(), "publisher_start": brattle.start.isoformat()},
            "doors": {"conditions": "Actual Widener entrances and native routes, controlled door text/time and calendar",
                      "parsed_door_window": parse_door_time,
                      "earlier": door_earlier, "expected_closed_at_arrival": door_soon, "other_door_also_closed": door_both},
            "latency_ms": latency_ms}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("project", "campus", "crosswalk", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--parse-door-time", action="store_true")
    parser.add_argument("--repeats", type=int, default=0)
    args = parser.parse_args()
    outcome = run(args.project.resolve(), args.campus, args.crosswalk, parse_door_time=args.parse_door_time,
                  repeats=args.repeats)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(outcome, indent=2, ensure_ascii=False), encoding="utf-8")
    print({category: {name: (case.get("status"), case.get("distance_m")) for name, case in cases.items()
                      if isinstance(case, dict)} for category, cases in outcome.items() if category != "latency_ms"})
