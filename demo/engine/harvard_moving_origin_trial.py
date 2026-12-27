"""Measure exact moving-origin reuse on real geometry with controlled positions and updates."""
import argparse
import csv
from dataclasses import dataclass, replace
from datetime import time, timedelta
from collections import defaultdict
import json
import math
from pathlib import Path
import random
import statistics
from time import perf_counter_ns
from unittest.mock import patch

from harvard_brattle_replay import load_notice
from harvard_graph import CambridgeGraph, Start
from harvard_live import LiveNavigation
from harvard_notices import at
from harvard_replanning import Overlay, Query, Replanner
from harvard_reviewed_footway_replay import publish


ARMS = {
    "dijkstra": {"joint": True},
    "astar": {"joint": True, "astar": True},
    "same_origin_astar": {"joint": True, "astar": True, "reuse": True},
    "moving_origin_astar": {"joint": True, "astar": True, "reuse": True, "moving_suffix": True},
    "moving_origin_dijkstra": {"joint": True, "reuse": True, "moving_suffix": True},
}
TOLERANCE_M = 1e-7


@dataclass(frozen=True)
class Frame:
    name: str
    start: Start
    closed: frozenset = frozenset()


def at_node(graph, node):
    return Start(graph.positions[node], node, (), 0.0)


def position_along(graph, edge, fraction):
    line = graph.segments[edge]
    point = line.interpolate(fraction, normalized=True)
    return graph.bind(point.x, point.y)


def follow(graph, path, closed=frozenset(), limit=10):
    """Choose mapped midpoints and vertices strictly before the target."""
    frames = []
    for edge in path.edges[:limit]:
        start = position_along(graph, edge, 0.65)
        if start is not None:
            frames.append(Frame("path_midpoint", start, closed))
        frames.append(Frame("path_vertex", at_node(graph, graph.arcs[edge].end), closed))
    return frames


def make_workload(graph, origin, goal, crossing_cut):
    start = at_node(graph, origin)
    goals = {goal}
    first = graph.search(start, goals, frozenset())
    assert first and len(first.edges) >= 4
    reroute = graph.search(start, goals, crossing_cut)
    assert reroute and len(reroute.edges) >= 4
    future_edge = first.edges[3]
    earlier = first.edges[0]
    earlier_reverse = {i for i in graph.physical[tuple(sorted((graph.arcs[earlier].start, graph.arcs[earlier].end)))]
                       if i != earlier}
    part_old = position_along(graph, earlier, 0.40)
    part_new = position_along(graph, earlier, 0.65)
    part_back = position_along(graph, earlier, 0.18)
    assert part_old and part_new and part_back
    on_track = [Frame("initial", start), *follow(graph, first)]
    downstream = at_node(graph, graph.arcs[earlier].end)
    mixed = [
        Frame("initial", start), Frame("repeat", start),
        Frame("close_discarded_prefix", downstream, frozenset({earlier})),
        Frame("close_future_route", downstream, frozenset({earlier, future_edge})),
        Frame("reopen_both", downstream), Frame("relocate_off_route", start),
        Frame("crossing_closure", start, crossing_cut), *follow(graph, reroute, crossing_cut, 5),
        Frame("crossing_reopening", start), Frame("restricted_first_direction", part_old, frozenset(earlier_reverse)),
        Frame("single_seed_forward", part_new, frozenset(earlier_reverse)),
        Frame("single_seed_backward", part_back, frozenset(earlier_reverse)),
        Frame("restore_both_directions", part_new),
    ]
    rng = random.Random(81221)
    walked = {origin, *(graph.arcs[edge].end for edge in first.edges)}
    outside = [n for n in sorted(graph.vertices - walked)
               if math.dist(graph.positions[n], graph.positions[origin]) < 250]
    rng.shuffle(outside)
    off_track = [Frame("off_route", at_node(graph, node)) for node in outside[:18]]
    return {"on_route": on_track, "mixed_updates": mixed, "off_route": off_track}


def scale_workload(graph, origin_xy, goal_xy):
    """Choose one comparable map area and an experimental link cut on a larger computational graph."""
    goal = min(graph.vertices, key=lambda node: math.dist(graph.positions[node], goal_xy))
    nearby = sorted(graph.vertices, key=lambda node: math.dist(graph.positions[node], origin_xy))[:20]
    for origin in nearby:
        start = at_node(graph, origin)
        path = graph.search(start, {goal}, frozenset())
        if path is None or len(path.edges) < 12:
            continue
        first = path.edges[0]
        if not all(position_along(graph, first, part) for part in (0.18, 0.40, 0.65)):
            continue
        for index in range(3, 10):
            arc = graph.arcs[path.edges[index]]
            blocked = frozenset(graph.physical[tuple(sorted((arc.start, arc.end)))])
            detour = graph.search(start, {goal}, blocked)
            if detour is not None and len(detour.edges) >= 4:
                return goal, make_workload(graph, origin, goal, blocked), list(sorted(blocked))
    raise ValueError("The pinned scale graph has no suitable matched route near Harvard Square")


def check_native_path(graph, query, overlay, path, reference):
    assert (reference is None) == (path is None)
    if path is None:
        return
    assert path.door == reference.door and abs(path.meters - reference.meters) <= TOLERANCE_M
    current = query.start.node
    meters = 0.0
    for index, edge in enumerate(path.edges):
        arc = graph.arcs[edge]
        assert graph.can_use(edge, overlay.closed, query.step_free)
        if index == 0 and current is None:
            meters += next(cost for node, cost, seed in query.start.seeds if seed == edge and node == arc.end)
        else:
            assert arc.start == current
            meters += arc.meters
        current = arc.end
    assert current == path.door and abs(path.meters - meters) <= TOLERANCE_M


def native_trials(graph, goal, workload, repeats, graph_name):
    results = []
    goals = frozenset({goal})
    order = list(ARMS)
    rng = random.Random(81221)
    for label, frames in workload.items():
        prepared = [(Query(frame.start, goals), Overlay(frame.closed)) for frame in frames]
        reference = [graph.search(query.start, goals, overlay.closed) for query, overlay in prepared]
        for run in range(repeats):
            rng.shuffle(order)
            for arm in order:
                for index, (frame, (query, overlay), expected) in enumerate(zip(frames, prepared, reference)):
                    began = perf_counter_ns()
                    if index == 0:
                        planner = Replanner(graph, **ARMS[arm])
                    path, _ = planner.route(query, overlay)
                    duration = perf_counter_ns() - began
                    check_native_path(graph, query, overlay, path, expected)
                    results.append({
                        "level": graph_name, "sequence": label, "run": run, "step": index, "case": frame.name,
                        "arm": arm, "ms": duration / 1e6, "expanded": planner.expanded, "reuse": planner.reuse_kind,
                        "distance_m": path.meters if path is not None else None,
                        "arc_count": len(path.edges) if path is not None else None,
                    })
    return results


def service_trials(options, claim, repeats):
    day = claim.start.date()
    template = LiveNavigation(**options)
    standard_yard = template.yard_policy
    policy = replace(standard_yard, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                     public_from=day, public_through=day, observed=day,
                     data={**standard_yard.data, "status_basis": "Controlled navigation service trial"})
    graph = template.nav.graph
    start_node = 7628615011
    before = claim.start - timedelta(minutes=10)
    during = claim.start + timedelta(minutes=2)
    reopen = claim.end + timedelta(minutes=1)

    def plan(nav, point, when):
        publish(nav, when, claim.source, claim)
        return nav.plan({"x": point[0], "y": point[1], "building": "widener",
                         "identity": "harvard_id", "step_free": False}, now=when)

    initial = graph.positions[start_node]
    with patch.object(template.yard_review, "load", return_value=policy):
        active = plan(template, initial, during)
        assert active["status"] == "ROUTE"
        detour_starts = follow(graph, graph.search(at_node(graph, start_node),
                              {4503189159}, template.nav.brattle_arcs), limit=6)
    items = [("initial", initial, before), ("repeat_same_origin", initial, before + timedelta(seconds=5)),
             ("closure", initial, during)]
    items.extend((frame.name, frame.start.point, during + timedelta(seconds=index + 3))
                 for index, frame in enumerate(detour_starts))
    items += [("reset_origin_same_closure", initial, during + timedelta(minutes=1)),
              ("reopening", initial, reopen)]
    reference = []
    rows = []
    for run in range(repeats):
        toggle = (False, True) if run % 2 == 0 else (True, False)
        for enabled in toggle:
            setup = perf_counter_ns()
            nav = LiveNavigation(**options, moving_origin=enabled, reuse_start_binding=False)
            setup_ms = (perf_counter_ns() - setup) / 1e6
            with patch.object(nav.yard_review, "load", return_value=policy):
                for index, (label, point, when) in enumerate(items):
                    began = perf_counter_ns()
                    doc = plan(nav, point, when)
                    json.dumps(doc, allow_nan=False)
                    duration = perf_counter_ns() - began
                    assert doc["status"] == "ROUTE", (label, doc["status"], doc.get("reason"))
                    blocked = {edge for line in doc["source_status"]["restriction_lines"] for edge in line["native_arc_ids"]}
                    used = set(doc["native_arc_ids"])
                    assert not blocked & used
                    signature = doc["door"]["node"], doc["distance_m"], doc["route"]
                    if len(reference) <= index:
                        reference.append(signature)
                    else:
                        door, meters, route = reference[index]
                        assert doc["door"]["node"] == door and abs(doc["distance_m"] - meters) <= TOLERANCE_M
                        assert doc["route"] == route
                    rows.append({
                        "level": "navigation_service", "sequence": "official_notice_replay", "run": run, "step": index,
                        "case": label, "arm": "moving_origin" if enabled else "existing",
                        "ms": duration / 1e6, "expanded": doc["native_search_expanded"], "reuse": doc.get("native_reuse"),
                        "distance_m": doc["distance_m"], "arc_count": len(used), "setup_ms": setup_ms if index == 0 else None,
                    })
    return rows


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["level"], row["sequence"], row["arm"])].append(row)
    result = []
    for (level, sequence, arm), values in groups.items():
        times = sorted(item["ms"] for item in values)
        setups = [item["setup_ms"] for item in values if item.get("setup_ms") is not None]
        expanded = statistics.mean(item["expanded"] for item in values)
        result.append({"level": level, "sequence": sequence, "arm": arm, "n": len(times),
                       "p50_ms": statistics.median(times), "p95_ms": times[math.ceil(len(times) * 0.95) - 1],
                       "p99_ms": times[math.ceil(len(times) * 0.99) - 1],
                       "median_setup_ms": statistics.median(setups) if setups else None, "mean_expanded": expanded,
                       "moving_hits": sum(item["reuse"] == "certified_suffix" for item in values),
                       "repeat_hits": sum(item["reuse"] == "same_origin" for item in values)})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--scale-graph", type=Path, help="Directory of a previously prepared municipal scale graph")
    parser.add_argument("--scale-repeats", type=int, default=7)
    args = parser.parse_args()
    options = dict(crosswalk_network=args.crosswalk / "brattle_reviewed_osm.json",
                   campus_sources=args.campus, jfk_network=args.jfk)
    began = perf_counter_ns()
    baseline = LiveNavigation(**options)
    baseline_setup_ms = (perf_counter_ns() - began) / 1e6
    receipt = json.loads((args.crosswalk / "e06_receipt.json").read_bytes())
    notice = load_notice(args.crosswalk, receipt)
    graph = baseline.nav.graph
    goal = 4503189159
    workload = make_workload(graph, 7628615011, goal, baseline.nav.brattle_arcs)
    rows = native_trials(graph, goal, workload, args.repeats, "harvard_jfk_osm")
    rows.extend(service_trials(options, notice, args.repeats))
    scale = None
    if args.scale_graph:
        began = perf_counter_ns()
        larger = CambridgeGraph(args.scale_graph / "nodes_and_ways.json", args.scale_graph / "graph.json")
        graph_setup_ms = (perf_counter_ns() - began) / 1e6
        target, larger_workload, cut = scale_workload(larger, graph.positions[7628615011], graph.positions[goal])
        rows.extend(native_trials(larger, target, larger_workload, args.scale_repeats, "municipal_campus_scale"))
        scale = {"graph_version": larger.version, "vertices": len(larger.vertices), "directed_arcs": len(larger.arcs),
                 "graph_setup_ms": graph_setup_ms, "controlled_link_cut": cut,
                 "classification": "Municipal geometry with experimental links; synthetic closures and movements"}
    args.output.mkdir(exist_ok=True, parents=True)
    with (args.output / "trials.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[*rows[0], "setup_ms"])
        writer.writeheader()
        writer.writerows(rows)
    report = {"graph_version": graph.version, "vertices": len(graph.vertices), "directed_arcs": len(graph.arcs),
              "using_full_service_setup_ms": baseline_setup_ms, "scale": scale,
              "source": notice.source, "source_sha256": receipt["sha256"], "rows": len(rows),
              "assumptions": "Modeled movements; historical schedule; controlled Yard access and library hours.",
              "correctness": {"cost_tolerance_m": TOLERANCE_M, "errors": 0,
                              "service_geometry_exact_match": True},
              "summary": summary(rows)}
    (args.output / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"{len(rows)} paired results, no detected distance or legality errors.")
