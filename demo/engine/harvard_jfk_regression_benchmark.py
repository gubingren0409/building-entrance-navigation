"""Matched warm API-cost check for old routes before and after the JFK patch."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from harvard_live import LiveNavigation
from harvard_notices import NY


def stats(samples):
    ordered = sorted(samples)
    return {"p50_ms": median(ordered), "p95_ms": ordered[(len(ordered)*95-1)//100],
            "p99_ms": ordered[(len(ordered)*99-1)//100]}


def measure(campus, crosswalk, jfk, repeats):
    engines, construction = [], []
    now = datetime(2026, 12, 25, 17, 30, tzinfo=NY)
    for patch in (None, jfk):
        t0 = perf_counter_ns()
        engine = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=patch)
        construction.append((perf_counter_ns() - t0) / 1e6)
        hours = {name: [(now - timedelta(hours=2), now + timedelta(hours=5))]
                 for name in ("lamont", "widener", "houghton")}
        engine.accept_refresh(({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "checked_at": now,
                                "status": "FETCHED", "claims": [], "calendar": (now.date(), hours)},))
        engines.append(engine)
    graph = engines[0].nav.graph
    nodes = sorted(graph.vertices)[::23]
    targets = ("morgan_gate", "solomon_gate", "lamont", "widener", "houghton")
    requests = [{"x": graph.positions[n][0], "y": graph.positions[n][1], "building": target,
                 "identity": "visitor" if target.endswith("gate") else "harvard_id", "step_free": False}
                for n in nodes for target in targets]
    depths = [[], []]
    counts = [{}, {}]
    differences = []
    times = []
    for pass_id in range(-1, repeats):
        for n, request in enumerate(requests):
            staged = [None, None]
            for arm in ((0, 1) if (pass_id + n) % 2 == 0 else (1, 0)):
                t0 = perf_counter_ns()
                result = engines[arm].plan(request, now=now)
                payload = json.dumps(result).encode("utf-8")
                latency = (perf_counter_ns() - t0) / 1e6
                assert payload
                if pass_id >= 0:
                    depths[arm].append(latency)
                    times.append({"pass": pass_id, "input": n, "arm": arm, "ms": latency, "status": result["status"]})
                staged[arm] = {k: result.get(k) for k in ("status", "door", "route", "distance_m", "arc_ids", "native_arc_ids")}
            if pass_id == 0:
                for arm, result in enumerate(staged):
                    reason = result["status"]
                    counts[arm][reason] = counts[arm].get(reason, 0) + 1
                if staged[0] != staged[1]:
                    differences.append({"input": request, "before": staged[0], "after": staged[1], "node": nodes[n//len(targets)]})
    return {"conditions": "Controlled library opening, reviewed campus policy, one discarded warm-up pass, alternating arm order",
            "timing_includes": ["state evaluation", "planning", "route assembly", "serialization"],
            "timing_excludes": ["browser rendering", "HTTP", "official-source network request"],
            "graph_counts": [[len(e.nav.graph.vertices), len(e.nav.graph.arcs)] for e in engines],
            "single_startup_ms": construction, "original_node_count": len(nodes), "inputs": len(requests), "repeats": repeats,
            "foot_route_counts": counts, "differences": differences,
            "before": stats(depths[0]), "after": stats(depths[1]), "durations": times}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeats", type=int, default=12)
    args = parser.parse_args()
    result = measure(args.campus, args.crosswalk, args.jfk, args.repeats)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result["inputs"], len(result["differences"]), result["before"], result["after"])
