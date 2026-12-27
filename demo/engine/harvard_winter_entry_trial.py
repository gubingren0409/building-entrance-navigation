"""Matched local comparison of two fixed requests and a shared-snapshot entrance selection."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns

from harvard_live import GATE_TARGETS, LiveNavigation, YARD_ENTRY
from harvard_notices import NY


CASES = (
    ("Dexter sidewalk", 8729088294, False),
    ("Dexter second approach", 4503189158, False),
    ("Dexter independent anchor", 11608858334, False),
    ("Harvard Square", 7628615011, False),
    ("JFK west", 7628615195, False),
    ("JFK east", 7628877404, False),
    ("JFK west avoid mapped steps", 7628615195, True),
    ("Dexter barrier point", 8709790587, False),
)


def independent_pick(rows):
    eligible = {name: row for name, row in rows.items() if row["status"] == "ROUTE" and row["gate_arc_ids"]}
    if not eligible:
        return None
    return sorted(eligible, key=lambda name: (eligible[name]["distance_m"], name))[0]


def signature(route):
    return (route["distance_m"], route["door"]["node"], route["route"], route.get("native_arc_ids", ()), route["gate_arc_ids"])


def measure(call):
    start = perf_counter_ns()
    result = call()
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    return result, (perf_counter_ns() - start) / 1_000_000


def distributions(times):
    q = quantiles(times, n=100, method="inclusive")
    return {"count": len(times), "p50_ms": median(times), "p95_ms": q[94], "p99_ms": q[98]}


def trial(args):
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(NY)
    navigation = LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                                jfk_network=args.jfk, yard_connector=args.yard_connector)
    assert navigation.snapshot(now)[1]["yard_access"]["public_access_posted"]
    rows = []
    for case, node, step_free in CASES:
        x, y = navigation.nav.graph.positions[node]
        data = {"x": x, "y": y, "building": YARD_ENTRY, "identity": "visitor", "step_free": step_free,
                "preferred_yard_gate": "dexter_gate"}

        def baseline():
            return {name: navigation.plan({**data, "building": target}, now=now) for name, target in GATE_TARGETS.items()}

        def shared():
            return navigation.plan(data, now=now)

        for _ in range(3):
            baseline()
            shared()
        for index in range(args.repeats):
            if index % 2:
                chosen, new_time = measure(shared)
                reference, old_time = measure(baseline)
            else:
                reference, old_time = measure(baseline)
                chosen, new_time = measure(shared)
            winner = independent_pick(reference)
            actual = chosen.get("gate_selection", {}).get("gate")
            assert winner == actual, (case, winner, actual, chosen["status"])
            if winner is not None:
                assert signature(reference[winner]) == signature(chosen), case
            rows.append({"case": case, "origin_node": node, "step_free": step_free, "repeat": index,
                         "expected_gate": winner, "actual_gate": actual, "result_status": chosen["status"],
                         "distance_m": chosen.get("distance_m"), "two_fixed_json_ms": old_time,
                         "shared_state_ms": new_time})
    comparison = {"two_fixed_requests": distributions([r["two_fixed_json_ms"] for r in rows]),
                  "one_shared_snapshot": distributions([r["shared_state_ms"] for r in rows])}
    return {"clock": now.isoformat(), "graph_version": navigation.nav.graph.version, "scope": "local compute and JSON",
            "summary": comparison, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard_connector", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--repeats", type=int, default=40)
    parser.add_argument("--now")
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("At least two repetitions are required.")
    result = trial(args)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(result["summary"]))
