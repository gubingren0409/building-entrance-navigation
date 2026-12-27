"""Check route invariance under the largest supported Kiosk crosswalk mask."""
import argparse
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path

from shapely.geometry import LineString
from shapely.ops import unary_union

from harvard_live import LiveNavigation, YARD_ENTRY
from harvard_notices import NY
from harvard_winter_entry_trial import CASES, signature


def brief(result):
    return {k: result[k] for k in ("status", "gate_names", "distance_m", "native_arc_ids", "route") if k in result}


def evaluate(args):
    clock = datetime.fromisoformat(args.now) if args.now else datetime.now(NY)
    walk = LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                          jfk_network=args.jfk, yard_connector=args.yard)
    state, status = walk.snapshot(clock)
    if not status["yard_access"] or not status["yard_access"]["public_access_posted"]:
        raise ValueError("Use a time inside the reviewed Yard window")
    graph = walk.nav.graph
    affected = walk.nav.brattle_arcs
    footprint = unary_union([graph.segments[edge] for edge in affected])
    masked_state = replace(state, closed_arcs=state.closed_arcs | affected)
    results = []
    for label, node, step_free in CASES:
        x, y = graph.positions[node]
        data = {"building": YARD_ENTRY, "x": x, "y": y, "identity": "visitor", "step_free": step_free}
        before = walk.plan_yard_entry(data, state, status, clock)
        after = walk.plan_yard_entry(data, masked_state, status, clock)
        route_exists = before["status"] == "ROUTE"
        overlaps = (LineString(before["route"]).intersects(footprint) if route_exists and len(before["route"]) > 1 else None)
        arc_hits = sorted(set(before.get("native_arc_ids", ())) & affected)
        still_exact = route_exists and after["status"] == "ROUTE" and signature(before) == signature(after)
        disjoint = route_exists and not arc_hits and overlaps is False
        if disjoint and not still_exact:
            raise AssertionError(f"A disjoint route changed for {label}")
        results.append({"case": label, "native_origin": node, "step_free": step_free, "open_graph": brief(before),
                        "all_scope_edges_closed": brief(after), "native_arc_hits": arc_hits,
                        "intersects_footprint": overlaps, "disjoint_route_candidate": disjoint, "route_unchanged": still_exact})
    return {"mode": "controlled graph mask only", "runtime_authorization_changed": False,
            "graph_version": graph.version, "clock": clock.isoformat(), "scope_arc_ids": sorted(affected),
            "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--now")
    args = parser.parse_args()
    result = evaluate(args)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    for row in result["results"]:
        print(row["case"], row["open_graph"]["status"], row["intersects_footprint"], row["route_unchanged"], row["disjoint_route_candidate"])
