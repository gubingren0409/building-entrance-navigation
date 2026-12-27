"""Test mapped connections from both Eliot Bridge landings to the Harvard graph."""
import argparse
from collections import defaultdict
from hashlib import sha256
from heapq import heappop, heappush
import json
import math
from pathlib import Path
from xml.etree import ElementTree

from shapely.geometry import Point, shape
from shapely.ops import transform
from shapely.strtree import STRtree

from harvard_crosswalk_network import load_reviewed_graph
from harvard_graph import DENIED, PROJECT
from harvard_jfk_extension import extend_jfk, xml_tags


# Entries give the MassGIS-confirmed Boston and Cambridge ends, in that order.
DECKS = {"north": (118278979, 1330532502, 1330532541), "south": (118278953, 1330532500, 1330532471)}
UNDERPASSES = frozenset({1545516496, 843894519})
UNRESOLVED_RIVERFRONT = frozenset({947048958, 1263862544, 1006227311})
CROSSING_TAGS = frozenset({"traffic_signals", "marked", "zebra"})
ALLOWED_NODE_BARRIERS = frozenset({None, "kerb", "bollard"})
MOTOR_ROADS = frozenset({"residential", "unclassified", "living_street", "service", "tertiary",
                         "secondary", "primary", "secondary_link", "primary_link"})


def directed_access(tags):
    return (tags.get("foot", tags.get("access")) not in DENIED
            and tags.get("oneway:foot", tags.get("oneway", "no")) == "no"
            and not any(tags.get(key) for key in ("foot:conditional", "access:conditional", "foot:forward", "foot:backward")))


def road_candidate(key, tags, strict, avoid_named_river=None):
    if (key in UNDERPASSES or not directed_access(tags)
            or any(tags.get(key, "no") != "no" for key in ("bridge", "tunnel", "indoor", "conveying"))
            or tags.get("layer", "0") != "0" or tags.get("construction")
            or tags.get("highway") not in {"footway", "pedestrian", "path", "cycleway"}):
        return False
    if avoid_named_river is None:
        avoid_named_river = strict
    if avoid_named_river and "paul dudley white" in tags.get("name", "").casefold():
        return False
    if tags.get("footway") == "crossing":
        if not strict:
            return True
        return (tags.get("crossing:markings") not in {None, "no"}
                or tags.get("crossing") in CROSSING_TAGS)
    if tags.get("highway") in {"pedestrian", "footway"} and tags.get("footway") != "traffic_island":
        return True
    return tags.get("foot") in {"designated", "yes"}


def load_snapshot(path):
    body = path.read_bytes()
    root = ElementTree.fromstring(body)
    nodes = {int(n.attrib["id"]): {"lon": float(n.attrib["lon"]), "lat": float(n.attrib["lat"]),
                                  "tags": xml_tags(n)} for n in root.findall("node")}
    ways = {int(w.attrib["id"]): {"version": w.get("version"), "tags": xml_tags(w),
                                 "nodes": [int(n.attrib["ref"]) for n in w.findall("nd")]}
            for w in root.findall("way")}
    xy = {i: PROJECT.transform(n["lon"], n["lat"]) for i, n in nodes.items()}
    return sha256(body).hexdigest(), nodes, ways, xy


def missing_support(key, tags):
    """Identify an explicit mapped feature that needs additional evidence."""
    if (key in UNDERPASSES or key in {deck[0] for deck in DECKS.values()} or not directed_access(tags)
            or tags.get("construction") or tags.get("indoor", "no") != "no"
            or tags.get("tunnel", "no") != "no" or tags.get("bridge", "no") != "no"
            or tags.get("layer", "0") != "0"):
        return None
    kind = tags.get("highway")
    if kind in {"footway", "pedestrian", "steps", "path", "cycleway"}:
        return "mapping_or_access_needs_review"
    if kind in MOTOR_ROADS and tags.get("sidewalk") in {"yes", "both", "left", "right", "separate"}:
        return "road_centerline_with_sidewalk_tag"
    return None


def network(ways, nodes, xy, strict, diagnostic=False, restored=frozenset(),
            avoid_named_river=None, excluded=frozenset()):
    outgoing = defaultdict(list)
    valid_nodes = {i for i, node in nodes.items() if directed_access(node["tags"])
                   and node["tags"].get("barrier") in ALLOWED_NODE_BARRIERS}
    for key, way in ways.items():
        if key in excluded:
            continue
        gap = None
        if not road_candidate(key, way["tags"], strict, avoid_named_river):
            if key in restored:
                gap = "controlled_underpass_geometry"
            elif diagnostic:
                gap = missing_support(key, way["tags"])
            if gap is None:
                continue
        for a, b in zip(way["nodes"], way["nodes"][1:]):
            if a == b or not {a, b} <= valid_nodes:
                continue
            meters = math.dist(xy[a], xy[b])
            if meters > 0:
                outgoing[a].append((b, key, meters, gap))
                outgoing[b].append((a, key, meters, gap))
    return outgoing


def search(source, targets, outgoing):
    costs = {source: (0, 0.0)}
    prior = {}
    queue = [(0, 0.0, source)]
    while queue:
        unsupported, meters, node = heappop(queue)
        if (unsupported, meters) != costs[node]:
            continue
        if node in targets:
            current = node
            edges = []
            while current != source:
                start, way, length, gap = prior[current]
                edges.append({"from": start, "to": current, "way": way, "meters": length, "unverified": gap})
                current = start
            return {"start": source, "end": node, "meters": meters, "edges": edges[::-1],
                    "unsupported_segments": unsupported, "frontier_nodes_seen": len(costs)}
        for end, way, length, gap in outgoing.get(node, ()):
            candidate = (unsupported + bool(gap), meters + length)
            if candidate < costs.get(end, (math.inf, math.inf)):
                costs[end] = candidate
                prior[end] = (node, way, length, gap)
                heappush(queue, (*candidate, end))
    return {"start": source, "end": None, "meters": None, "edges": [], "unsupported_segments": None,
            "frontier_nodes_seen": len(costs)}


def reachable(seeds, outgoing):
    visited = set(seeds)
    pending = list(seeds)
    while pending:
        for node, _, _, _ in outgoing.get(pending.pop(), ()):
            if node not in visited:
                visited.add(node)
                pending.append(node)
    return visited


def nearby_components(candidate, matches, nodes, ways, xy):
    campus = {n for n in reachable(matches, candidate) if n in candidate}
    ordered = sorted(campus)
    if not ordered:
        return {}
    tree = STRtree([Point(xy[node]) for node in ordered])
    ways_at = defaultdict(list)
    for key, way in ways.items():
        for node in way["nodes"]:
            ways_at[node].append({"id": key, "tags": way["tags"]})
    output = {}
    for side, (_, _, start) in DECKS.items():
        shore = sorted(reachable({start}, candidate))
        pairs = [(node, ordered[index]) for node, index in zip(shore, tree.nearest([Point(xy[n]) for n in shore]), strict=True)]
        gaps = sorted((math.dist(xy[node], xy[target]), node, target) for node, target in pairs)[:5]
        output[side] = [{"gap_m": float(distance), "shore": {"node": node, **nodes[node], "ways": ways_at[node]},
                         "campus": {"node": target, **nodes[target], "ways": ways_at[target]}}
                        for distance, node, target in gaps]
    return output


def city_geometry_check(path, nearest):
    body = path.read_bytes()
    features = json.loads(body)["features"]
    geometries = [transform(PROJECT.transform, shape(feature["geometry"])) for feature in features]
    tree = STRtree(geometries)
    result = {}
    for side, gaps in nearest.items():
        pair = gaps[0]
        endpoints = [Point(PROJECT.transform(pair[key]["lon"], pair[key]["lat"])) for key in ("shore", "campus")]
        indices = [int(index) for index in tree.nearest(endpoints)]
        first, second = (geometries[index] for index in indices)
        result[side] = {"records": [{"array_index": index, "type": features[index]["properties"]["TYPE"],
                                    "distance_to_osm_node_m": point.distance(geometries[index])}
                                   for point, index in zip(endpoints, indices, strict=True)],
                        "nearby_city_line_separation_m": first.distance(second),
                        "city_lines_intersect_planimetrically": first.intersects(second)}
    return {"sha256": sha256(body).hexdigest(), "feature_count": len(features), "pairs": result}


def probe(snapshot, crosswalks, jfk, city_sidewalks=None):
    digest, nodes, ways, xy = load_snapshot(snapshot)
    base = extend_jfk(load_reviewed_graph(crosswalks), jfk)
    matches = {i for i in base.vertices & xy.keys() if math.dist(base.positions[i], xy[i]) <= 0.05}
    assert all(set(ways[key]["nodes"]) == {boston, cambridge} for key, boston, cambridge in DECKS.values())
    outcomes = {}
    proximity = {}
    for label, strict, diagnostic in (("inland_marked", True, False), ("broader_osm_candidate", False, False),
                                      ("unqualified_connection_diagnostic", False, True)):
        candidate = network(ways, nodes, xy, strict, diagnostic)
        result = {side: search(cambridge, matches, candidate) for side, (_, _, cambridge) in DECKS.items()}
        result["boston_approach_between_decks"] = search(DECKS["north"][1], {DECKS["south"][1]}, candidate)
        result["cambridge_approach_between_decks"] = search(DECKS["north"][2], {DECKS["south"][2]}, candidate)
        result["candidate_vertices"] = len(candidate)
        result["candidate_directional_edges"] = sum(map(len, candidate.values()))
        outcomes[label] = result
        if strict:
            proximity = nearby_components(candidate, matches, nodes, ways, xy)
    crossing_and_river = {}
    configurations = (("allow_named_river_keep_marked", True, False, frozenset()),
                      ("avoid_named_river_allow_unmarked", False, True, frozenset()),
                      ("avoid_three_unresolved_ways", False, False, UNRESOLVED_RIVERFRONT),
                      ("avoid_three_unresolved_keep_marked", True, False, UNRESOLVED_RIVERFRONT))
    for label, marked, avoid_named, excluded in configurations:
        candidate = network(ways, nodes, xy, marked, avoid_named_river=avoid_named, excluded=excluded)
        crossing_and_river[label] = {side: search(cambridge, matches, candidate)
                                    for side, (_, _, cambridge) in DECKS.items()}
    controlled = {}
    for restored in ({1545516496}, {843894519}, UNDERPASSES):
        candidate = network(ways, nodes, xy, False, True, restored)
        result = {side: search(cambridge, matches, candidate) for side, (_, _, cambridge) in DECKS.items()}
        result["boston_approach_between_decks"] = search(DECKS["north"][1], {DECKS["south"][1]}, candidate)
        result["cambridge_approach_between_decks"] = search(DECKS["north"][2], {DECKS["south"][2]}, candidate)
        controlled["+".join(str(key) for key in sorted(restored))] = result
    used_ways = {edge["way"] for arm in (*outcomes.values(), *controlled.values(), *crossing_and_river.values())
                 for result in arm.values() if isinstance(result, dict)
                 for edge in result["edges"]}
    used_nodes = {node for key in used_ways for node in ways[key]["nodes"]}
    report = {"snapshot_sha256": digest, "base_graph_version": base.version, "base_vertices": len(base.vertices),
              "base_directional_edges": len(base.arcs), "possible_shared_vertices": len(matches), "routes": outcomes,
              "crossing_and_river_sensitivity": crossing_and_river,
              "controlled_underpass_geometry_readmission": controlled,
              "nearest_component_endpoints_geometry_only": proximity,
              "ways": {i: ways[i] for i in sorted(used_ways)}, "nodes": {i: nodes[i] for i in sorted(used_nodes)}}
    if city_sidewalks:
        report["municipal_geometry_only"] = city_geometry_check(city_sidewalks, proximity)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("crosswalks", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--city-sidewalks", type=Path)
    args = parser.parse_args()
    data = probe(args.snapshot, args.crosswalks, args.jfk, args.city_sidewalks)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    for mode, arm in data["routes"].items():
        for role, result in arm.items():
            if isinstance(result, dict):
                print(mode, role, result["end"], result["meters"], len(result["edges"]),
                      result["unsupported_segments"], result["frontier_nodes_seen"])
