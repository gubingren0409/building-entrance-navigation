"""Compare JFK coverage and the user-requested frontage preference."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
import json
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns

from harvard_jfk_detour import FRONTAGE_PAIRS, FRONTAGE_WAY, WALKWAY
from harvard_live import LiveNavigation
from harvard_notices import NY


CLOCK = datetime(2026, 12, 26, 11, tzinfo=NY)
ORIGINS = {"east by Winthrop": 7628856072, "Winthrop crossing approach": 7628856055,
           "east above the frontage": 7628856069, "west-side control": 7628615112,
           "far east river approach": 7628877404, "Dexter control": 8729088294}


def brief(doc):
    return {k: doc.get(k) for k in ("status", "start", "distance_m", "route", "door", "gate_names", "native_arc_ids",
                                    "arc_ids", "arrival_scope", "walkway_avoidance", "permission_verified_at_site")}


def run(args):
    options = {"campus_sources": args.campus, "crosswalk_network": args.crosswalks,
               "jfk_network": args.jfk, "yard_connector": args.yard}
    original = LiveNavigation(**options)
    updated = LiveNavigation(**options, jfk_detour=args.detour)
    g = updated.nav.graph
    base_graph = original.nav.graph
    old_mask = frozenset(i for pair in FRONTAGE_PAIRS for i in base_graph.physical[tuple(sorted(pair))]
                         if base_graph.arcs[i].way == FRONTAGE_WAY)
    assert old_mask == updated.frontage_arcs
    without, status = original.snapshot(CLOCK)
    old_avoid = replace(without, closed_arcs=without.closed_arcs | old_mask)
    def query(point, title="yard_entry", profile="visitor", steps=False):
        return {"x": point[0], "y": point[1], "building": title, "identity": profile, "step_free": steps}
    requests = {name: query(g.positions[node]) for name, node in ORIGINS.items()}
    middle = g.segments[max(old_mask)].interpolate(.5, normalized=True)
    requests["middle of excluded sidewalk"] = query((middle.x, middle.y))
    requests["steps avoided at Winthrop"] = query(g.positions[ORIGINS["east by Winthrop"]], steps=True)
    cases = {}
    readings = []
    for name, req in requests.items():
        before = original.plan(req, now=CLOCK)
        before_preference = original.plan_with_state(req, old_avoid, status, CLOCK, True)
        modes = {"normal": req, "avoid": {**req, "avoid_walkway": WALKWAY}}
        results = {key: updated.plan(data, now=CLOCK) for key, data in modes.items()}
        avoided = results["avoid"]
        if avoided["status"] == "ROUTE":
            assert not old_mask.intersection(avoided.get("native_arc_ids", ()))
        for repeat in range(args.repeats):
            for arm in (list(modes) if repeat % 2 == 0 else list(reversed(modes))):
                begin = perf_counter_ns()
                result = updated.plan(modes[arm], now=CLOCK)
                payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
                readings.append({"case": name, "arm": arm, "repeat": repeat, "ms": (perf_counter_ns()-begin)/1e6,
                                 "bytes": len(payload.encode()), "status": result["status"]})
                assert brief(result) == brief(results[arm])
        cases[name] = {"input": req, "original_normal": brief(before), "original_with_test_mask": brief(before_preference),
                       "extended_normal": brief(results["normal"]), "extended_avoidance": brief(avoided)}

    for key in ("east by Winthrop", "Winthrop crossing approach", "far east river approach"):
        assert cases[key]["original_with_test_mask"]["status"] != "ROUTE"
        assert cases[key]["extended_avoidance"]["status"] == "ROUTE"
    assert cases["steps avoided at Winthrop"]["extended_avoidance"]["status"] != "ROUTE"
    assert cases["middle of excluded sidewalk"]["extended_avoidance"]["status"] != "ROUTE"
    assert all(cases[n]["extended_normal"]["route"] == cases[n]["extended_avoidance"]["route"]
               for n in ("east above the frontage", "west-side control", "Dexter control"))

    hours = [(CLOCK - timedelta(hours=1), CLOCK + timedelta(hours=2))]
    updated.rows = ({"id": "D01", "status": "FETCHED", "checked_at": CLOCK, "claims": (),
                     "calendar": (CLOCK.date(), dict.fromkeys(("lamont", "widener", "houghton"), hours))},)
    origin = g.positions[ORIGINS["Winthrop crossing approach"]]
    libraries = {}
    for building in ("lamont", "widener", "houghton"):
        req = query(origin, building, "harvard_id")
        a, b = updated.plan(req, now=CLOCK), updated.plan({**req, "avoid_walkway": WALKWAY}, now=CLOCK)
        if b["status"] == "ROUTE":
            assert not old_mask.intersection(b.get("native_arc_ids", ()))
        libraries[building] = {"input": req, "normal": brief(a), "avoidance": brief(b)}
    distributions = {}
    for arm in ("normal", "avoid"):
        samples = [r["ms"] for r in readings if r["arm"] == arm]
        q = quantiles(samples, n=100, method="inclusive")
        distributions[arm] = {"n": len(samples), "p50_ms": median(samples), "p95_ms": q[94], "p99_ms": q[98]}
    return {"clock": CLOCK.isoformat(), "source_permit_is_not_an_active_graph_closure": True,
            "old_graph_size": [len(base_graph.vertices), len(base_graph.arcs)],
            "new_graph_size": [len(g.vertices), len(g.arcs)], "old_version": base_graph.version,
            "new_version": g.version, "excluded_arcs": sorted(old_mask), "yard_cases": cases,
            "libraries_under_controlled_hours": libraries, "timing_includes": "plan and JSON serialization, excluding network",
            "local_latency": distributions, "timings": readings}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("campus", "crosswalks", "jfk", "yard", "detour", "output"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--repeats", type=int, default=28)
    args = parser.parse_args()
    result = run(args)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(result["new_graph_size"], result["local_latency"])
    for label, result in result["yard_cases"].items():
        print(label, result["extended_normal"]["distance_m"], result["extended_avoidance"]["status"],
              result["extended_avoidance"]["distance_m"])
