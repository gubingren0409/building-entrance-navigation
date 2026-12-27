"""Exercise a claim-scoped exception on reviewed Fresh Pond path sections."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns

from harvard_graph import CambridgeGraph, DENIED, PROJECT, Start
from harvard_notices import NY
from harvard_replanning import Overlay, Query, Replanner
from harvard_scoped_footway_masks import ScopedFootwayMask, compose_footway_masks


REVIEW_SHA256 = "81cd858a0730fe63882e43c86bb239a15ec77f9f13c6e1151186a69a2841bf6a"
EXCERPT_SHA256 = "3bcfcc29353426578b9d608d0fdfa7815c3786b9cc795725fc57c0b50e5a1b0c"
DETAIL_SHA256 = "67f685c682b7de4ace39f9f2aa2cf040934bcc1a549c8d63c80d029586505894"
START_NODE, END_NODE = 61325339, 61325747
TIME = datetime(2014, 7, 1, 10, tzinfo=NY)
END = TIME + timedelta(hours=2)


def load_review(path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError("The independently reviewed urban path sections changed")
    return json.loads(raw)


def bind_notice(review, source_path, detail_path):
    source, = [row for row in json.loads(source_path.read_bytes())["documents"] if row["id"] == "P07"]
    text = source["text"]
    actual = sha256(text.encode()).hexdigest()
    if actual != EXCERPT_SHA256 or source["url"] != review["historic_sources"]["official_archive_receipt"]["url"]:
        raise ValueError("The supplied notice does not match the independently reviewed Kingsley source")
    raw = detail_path.read_bytes()
    if sha256(raw).hexdigest() != DETAIL_SHA256:
        raise ValueError("The frozen text-analysis evidence changed")
    detail, = [row for row in json.loads(raw)["details"] if row["document"] == source["id"]]
    exception = detail["exclusion"]
    if (detail["kind"] != "path_excluded_from_this_closure" or detail["closed_area"] != "Kingsley Park"
            or exception["site"].casefold() != "lower perimeter path" or text[slice(*exception["site_span"])] != exception["site"]
            or detail["independent_open_status"] != "UNKNOWN" or detail["usable_as_live_update"]):
        raise ValueError("No matching path exception for the controlled Kingsley replay")
    return {"source_url": source["url"], "excerpt_sha256": actual, "path_details_sha256": DETAIL_SHA256,
            "scope": detail["closed_area"], "excluded_path": exception["site"], "open_status": "UNKNOWN",
            "activation": "controlled historical replay only"}


def graph_from_review(review):
    coords = {int(key): tuple(point) for key, point in review["coordinates_4326_lon_lat"].items()}
    elements = [{"type": "node", "id": node, "lon": lon, "lat": lat} for node, (lon, lat) in coords.items()]
    positions = {node: PROJECT.transform(*point) for node, point in coords.items()}
    ways = {}
    chains = {}
    for name in ("current_upper", "current_lower"):
        ordered = [START_NODE]
        for section in review[name]["way_sections"]:
            nodes, tags = section["forward_nodes"], section["tags"]
            if (nodes[0] != ordered[-1] or nodes[::-1] != section["reverse_nodes"]
                    or tags.get("foot") != "designated" or tags.get("access") in DENIED
                    or tags.get("oneway:foot", "no") != "no"
                    or any(tags.get(key) for key in ("foot:conditional", "access:conditional", "foot:forward", "foot:backward"))):
                raise ValueError("Independent bidirectional ordinary-foot evidence is missing")
            way = {"type": "way", "id": section["way"], "nodes": nodes, "tags": tags}
            if ways.setdefault(way["id"], way) != way:
                raise ValueError("Repeated path section has incompatible geometry")
            ordered.extend(nodes[1:])
        if ordered != review[name]["forward_nodes"] or ordered[-1] != END_NODE:
            raise ValueError("The path does not connect the two reviewed route points")
        chains[name] = ordered
    arcs = []
    for way in ways.values():
        for u, v in zip(way["nodes"], way["nodes"][1:]):
            data = {"way": way["id"], "weight": math.dist(positions[u], positions[v]), "step_free_unverified": True}
            arcs.extend(([u, v, data], [v, u, data]))
    lon, lat = zip(*coords.values())
    graph = CambridgeGraph(components=({"elements": elements + list(ways.values()), "bounds": {
        "minlon": min(lon), "maxlon": max(lon), "minlat": min(lat), "maxlat": max(lat)}}, arcs))
    return graph, chains


def arc_ids(graph, nodes):
    lookup = {(edge.start, edge.end): edge.id for edge in graph.arcs}
    return frozenset(lookup[u, v] for u, v in nodes)


def replay_cases(graph, review, chains):
    lower = chains["current_lower"]
    shoreline = arc_ids(graph, [*zip(lower, lower[1:]), *zip(lower[1:], lower)])
    upper_cut = arc_ids(graph, review["controlled_upper_path_block_both_directions"])
    lower_cut = arc_ids(graph, review["controlled_independent_lower_path_block_both_directions"])
    if upper_cut & shoreline or not lower_cut < shoreline:
        raise ValueError("The independent cuts must be on distinct path alternatives")
    park = ScopedFootwayMask("park-context", graph.version, TIME, END, upper_cut | shoreline, shoreline)
    obstruction = ScopedFootwayMask("independent-lower-obstruction", graph.version, TIME + timedelta(minutes=10),
                                    TIME + timedelta(minutes=20), lower_cut)
    return {
        "base": (TIME - timedelta(seconds=1), (park,), False),
        "coarse_blanket": (TIME, (replace(park, exceptions=frozenset()),), False),
        "per_claim_exception": (TIME, (park,), False),
        "same_scope_refresh": (TIME + timedelta(minutes=5), (park,), False),
        "independent_lower_obstruction": (obstruction.start, (park, obstruction), False),
        "resume_lower_while_park_restriction_remains": (obstruction.end, (park, obstruction), False),
        "no_verified_step_free_route": (obstruction.end, (park, obstruction), True),
        "park_mask_expires": (END, (park, obstruction), False),
    }


def replay(review, binding, repeats):
    graph, chains = graph_from_review(review)
    cases = replay_cases(graph, review, chains)
    configurations = {"dijkstra": {}, "astar_reuse": {"astar": True, "joint": True, "reuse": True}}
    results = {}
    for arm in configurations:
        results[arm] = {key: {"runtime_ms": []} for key in cases}
    groups = (tuple(configurations), tuple(reversed(configurations)))
    for i in range(repeats):
        for arm in groups[i % 2]:
            replanner = Replanner(graph, **configurations[arm])
            for key, (now, masks, step_free) in cases.items():
                engine = Replanner(graph, **configurations[arm]) if step_free else replanner
                start = Start(graph.positions[START_NODE], START_NODE, (), 0)
                query = Query(start, frozenset({END_NODE}), step_free=step_free, profile="controlled pedestrian")
                t0 = perf_counter_ns()
                closed = compose_footway_masks(graph, masks, now)
                path, reused = engine.route(query, Overlay(closed))
                points = graph.geometry(start, path) if path else None
                elapsed = (perf_counter_ns() - t0)/1e6
                record = {"status": "PATH" if path else "NO_PATH", "meters": path.meters if path else None,
                          "node_chain": [START_NODE, *(graph.arcs[arc].end for arc in path.edges)] if path else None,
                          "geometry": points, "arc_ids": path.edges if path else (), "closed_arcs": sorted(closed),
                          "queried_at": now.isoformat(), "reused": reused, "expanded": engine.expanded,
                          "step_free_required": step_free,
                          "active_claims": [mask.claim_id for mask in masks if mask.start <= now < mask.end]}
                results[arm][key].update(record)
                results[arm][key]["runtime_ms"].append(elapsed)
                if path and any(not graph.can_use(edge, closed, step_free) for edge in path.edges):
                    raise ValueError("Returned a path across a restricted edge")
    expected = {**review["routing_checks"], "no_verified_step_free_route": {"status":"NO_PATH"},
                "same_scope_refresh": review["routing_checks"]["per_claim_exception"],
                "park_mask_expires": review["routing_checks"]["base"]}
    for arm, trace in results.items():
        for key, result in trace.items():
            target = expected[key]
            if (result["status"] != target["status"] or (result["status"] == "PATH" and
                    (result["node_chain"] != target["nodes"] or not math.isclose(result["meters"], target["meters"], abs_tol=1e-7)))):
                raise ValueError(f"{arm} differs from independent Dijkstra: {key}")
            samples = result["runtime_ms"]
            result.update(p50_ms=median(samples), p95_ms=quantiles(samples, n=20, method="inclusive")[18] if repeats>1 else None)
    return {"conditions": "Reviewed current two-corridor path graph, City 2014 source for named scope, controlled replay clock independent of published date granularity",
            "current_graph_version": graph.version, "arcs":len(graph.arcs), "vertices":len(graph.vertices),
            "scope_review_sha256": REVIEW_SHA256, "text_scope_binding": binding, "historic_sources": review["historic_sources"],
            "current_osm_receipt": review["current_osm_receipt"], "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--details", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=80)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("Use at least one replay")
    review = load_review(args.review)
    trace = replay(review, bind_notice(review, args.source, args.details), args.repeats)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
    print({arm: [(key, row["status"], row["meters"], row["reused"], round(row["p50_ms"],3))
                 for key, row in values.items()] for arm, values in trace["results"].items()})
