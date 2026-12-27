"""Paired planning benchmark on native arcs and explicitly controlled updates."""
import argparse
import csv
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import platform
import random
from time import perf_counter_ns, process_time_ns

import networkx as nx
import psutil

from harvard_graph import CambridgeGraph, Start
from harvard_replanning import Overlay, Query, Replanner


GROUPS = {
    "dijkstra_per_door": {},
    "astar_per_door": {"astar": True},
    "joint_dijkstra": {"joint": True},
    "joint_astar": {"joint": True, "astar": True},
    "reuse_astar": {"astar": True, "reuse": True},
    "joint_astar_reuse": {"joint": True, "astar": True, "reuse": True},
    "static_reverse_potential": {"joint": True, "reverse_potential": True},
}


def queries(graph, seed, iterations):
    rnd = random.Random(seed)
    vertices = largest_component(graph)
    edges = list(range(len(graph.arcs)))
    first = 688404542 if 688404542 in graph.vertices else rnd.choice(vertices)
    candidates = [node for node in (8723387678, 11038367331) if node in graph.vertices]
    if len(candidates) < 2:
        candidates = rnd.sample(vertices, 2)
    query = Query(Start(graph.positions[first], first, (), 0), frozenset(candidates))
    closed = set()
    penalties = {}
    for index in range(iterations):
        slot = index % 20
        action = "unchanged"
        if slot in (1, 2, 3, 4, 8):
            closed.update(rnd.sample(edges, min(len(edges), 1 if slot < 4 else 15)))
            action = "closure"
        if slot in (5, 12):
            closed.clear()
            action = "reopening"
        if slot == 6:
            penalties.clear()
            action = "weight_decrease"
        if slot in (7, 9):
            penalties.update((edge, rnd.uniform(1, 30)) for edge in rnd.sample(edges, 5))
            action = "weight_increase"
        if slot == 10:
            node = rnd.choice(vertices)
            query = replace(query, start=Start(graph.positions[node], node, (), 0))
            action = "move"
        if slot == 11:
            query = replace(query, step_free=not query.step_free, profile="changed")
            action = "profile"
        if slot == 13:
            query = replace(query, goals=frozenset({min(query.goals)}))
            action = "entrance_closed"
        if slot == 14:
            query = replace(query, goals=frozenset(candidates), preferred=max(candidates))
            action = "entrance_reopened"
        if slot == 15:
            query = replace(query, goals=frozenset(rnd.sample(vertices, min(6, len(vertices)))), preferred=None)
            action = "multiple_test_goals"
        if slot == 16:
            query = replace(query, goals=frozenset(candidates), preferred=None)
            action = "original_test_goals"
        yield index, action, query, frozenset(closed), dict(penalties)


def largest_component(graph):
    net = nx.Graph()
    net.add_nodes_from(graph.vertices)
    net.add_edges_from((a.start, a.end) for a in graph.arcs if not a.restricted)
    return sorted(max(nx.connected_components(net), key=len))


def oracle_graph(graph):
    net = nx.MultiDiGraph()
    net.add_nodes_from(graph.vertices)
    for arc in graph.arcs:
        if not arc.restricted:
            net.add_edge(arc.start, arc.end, key=arc.id, meters=arc.meters, stairs=arc.stairs)
    return net


def oracle(net, query, overlay):
    closed = overlay.closed
    penalties = dict(overlay.penalties)
    def cost(_u, _v, parallel):
        return min((row["meters"] + penalties.get(k, 0.0) for k, row in parallel.items()
                    if k not in closed and not (query.step_free and row["stairs"])), default=None)
    node = query.start.node
    dist = nx.single_source_dijkstra_path_length(net, node, weight=cost)
    if query.preferred in query.goals and query.preferred in dist:
        return dist[query.preferred]
    return min((dist.get(goal, math.inf) for goal in query.goals), default=math.inf)


def validate(graph, query, overlay, path, ref):
    if path is None:
        assert math.isinf(ref)
        return
    assert path.door in query.goals and math.isclose(path.meters, ref, abs_tol=1e-6)
    node, distance = query.start.node, 0.0
    penalties = dict(overlay.penalties)
    for edge_id in path.edges:
        arc = graph.arcs[edge_id]
        assert arc.start == node and edge_id not in overlay.closed and not arc.restricted
        assert not (query.step_free and arc.stairs)
        node = arc.end
        distance += arc.meters + penalties.get(edge_id, 0)
    assert path.door == node and math.isclose(distance, ref, abs_tol=1e-6)


def benchmark(graph, rounds, iterations, output, seed=741533):
    raw = []
    reference_network = oracle_graph(graph)
    rnd = random.Random(seed + 1)
    for round_id in range(rounds):
        workload = list(queries(graph, seed + round_id, iterations))
        expected = [oracle(reference_network, q, Overlay(c, tuple(sorted(p.items())))) for _, _, q, c, p in workload]
        names = list(GROUPS)
        rnd.shuffle(names)
        for order, name in enumerate(names):
            process = psutil.Process()
            cold_start = perf_counter_ns()
            planner = Replanner(graph, **GROUPS[name])
            init_ns = perf_counter_ns() - cold_start
            before = process.memory_info().rss
            for (index, event, query, closed, penalties), ref in zip(workload, expected):
                cpu_at = process_time_ns()
                dispatch = perf_counter_ns()
                overlay = Overlay(closed, tuple(sorted(penalties.items())))
                search_at = perf_counter_ns()
                path, hit = planner.route(query, overlay)
                encoded_at = perf_counter_ns()
                result = None if path is None else {
                    "door": path.door, "cost": path.meters,
                    "geometry": graph.geometry(query.start, path), "edges": path.edges,
                }
                payload = json.dumps(result, allow_nan=False).encode()
                ended = perf_counter_ns()
                cpu_ns = process_time_ns() - cpu_at
                validate(graph, query, overlay, path, ref)
                raw.append({
                    "round": round_id, "order": order, "index": index, "method": name,
                    "event": event, "case_seed": seed + round_id, "init_ns": init_ns if index == 0 else 0,
                    "state_ns": search_at - dispatch, "search_ns": encoded_at - search_at,
                    "output_ns": ended - encoded_at, "wall_ns": ended - dispatch,
                    "cpu_ns": cpu_ns, "start": query.start.node, "goals": len(query.goals),
                    "closed_arc_count": len(closed), "reuse": hit, "expanded": planner.expanded,
                    "cost": path.meters if path else None, "door": path.door if path else None,
                    "reference": ref if math.isfinite(ref) else None, "output_bytes": len(payload),
                    "rss_at_arm_start": before, "rss_sample": process.memory_info().rss,
                })
    with output.open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(raw[0]))
        writer.writeheader()
        writer.writerows(raw)
    return raw


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--rounds", default=8, type=int)
    p.add_argument("--iterations", default=100, type=int)
    p.add_argument("--osm", type=Path)
    p.add_argument("--graph", type=Path)
    a = p.parse_args()
    t0 = perf_counter_ns()
    graph = CambridgeGraph(a.osm, a.graph)
    meta = {
        "graph_prepare_ns": perf_counter_ns() - t0, "arcs": len(graph.arcs), "vertices": len(graph.vertices),
        "graph": graph.version, "platform": platform.platform(), "python": platform.python_version(),
        "cpu": platform.processor(), "scope": "controlled updates, real static geometry",
    }
    rows = benchmark(graph, a.rounds, a.iterations, a.csv)
    meta["oracle_checks"] = len(rows)
    a.csv.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf8")
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
