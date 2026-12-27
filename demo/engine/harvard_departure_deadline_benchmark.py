"""Measure forecast geometry checks against the exact prior archived implementation."""
import argparse
import ast
from datetime import datetime
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from zipfile import ZipFile

import harvard_live


def archived_checker(prior_package):
    with ZipFile(prior_package) as archive:
        prior = ast.parse(archive.read("project/demo/engine/harvard_live.py"))
    original = next(node for cls in prior.body if isinstance(cls, ast.ClassDef) and cls.name == "LiveNavigation"
                    for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "upcoming_conflict")
    context = vars(harvard_live).copy()
    exec(compile(ast.Module(body=[original], type_ignores=[]), "<prior-upcoming-conflict>", "exec"), context)
    return context["upcoming_conflict"]


def compare(prior_package, campus, crosswalk, receipt):
    old = archived_checker(prior_package)
    engine = harvard_live.LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk)
    proof = json.loads(receipt.read_bytes())
    route = proof["first_route"]["route"]
    upcoming = proof["first_route"]["source_status"]["upcoming"]
    initial = proof["first_route"]["source_status"]["evaluated_at"]
    scenarios = (
        ("no_pending_notice", initial, []),
        ("published_before_route_departure_cutoff", initial, upcoming),
        ("departure_overlaps_active_window", proof["simulated_check_at"], upcoming),
    )
    rows = []
    for name, route_time, notices in scenarios:
        now = datetime.fromisoformat(route_time)
        expected = old(engine, route, notices, now)
        actual, deadline = engine.upcoming_route_check(route, notices, now)
        assert expected == actual
        implementations = {"previous": lambda: old(engine, route, notices, now),
                           "deadline": lambda: engine.upcoming_route_check(route, notices, now)}
        times = {key: [] for key in implementations}
        for trial in range(65):
            order = list(implementations.items())[::1 if trial % 2 == 0 else -1]
            for key, run in order:
                start = perf_counter_ns()
                run()
                elapsed_ms = (perf_counter_ns() - start) / 1e6
                if trial >= 5:
                    times[key].append(elapsed_ms)
        summary = {key: {"p50_ms": median(values), "p95_ms": sorted(values)[56]} for key, values in times.items()}
        rows.append({"scenario": name, "same_conflict": True, "deadline": str(deadline) if deadline else None,
                     "timings": summary, "samples_ms": times})
    return {"pairs_per_case": 60, "run_order": "alternating", "warmup_pairs_per_case": 5,
            "scope": "Route geometry and the forecast only. Excludes backend planning and browser polling.",
            "conditions": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prior_package", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    results = compare(args.prior_package, args.campus, args.crosswalk, args.receipt)
    args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for row in results["conditions"]:
        print(row["scenario"], row["timings"])
