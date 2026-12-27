"""Add reviewed sidewalk connections around the 48 JFK frontage."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from xml.etree import ElementTree

from shapely.geometry import LineString, shape
from shapely.ops import transform, unary_union

from harvard_crosswalk_network import load_reviewed_graph
from harvard_graph import CambridgeGraph, PROJECT
from harvard_jfk_extension import boundary_way, extend_jfk, node_xy, safe_node, walkable, xml_tags


WALKWAY = "48-jfk"
PERMIT_ID = "1219790"
FRONTAGE_WAY = 843886546
FRONTAGE_PAIRS = ((7628856072, 11964409901), (11964409901, 7629147527))
TRACES = (
    (11964409902, ((816847856, 11964409905), (816847856, 7629147522),
                   (816847856, 11964409908), (816847856, 7628856055))),
    (7629147526, ((1331083470, 11501719795), (1394906075, 12912031863), (816847858, 13571207554),
                  (816847858, 12912031864), (1394906076, 12315748419), (1331083469, 7629147525),
                  (845378630, 7628877217), (845378630, 7628877218), (816847833, 7628877219),
                  (816847833, 7628877220), (816847833, 11875072370))),
)
ELIOT_CROSSING = 816847848
ELIOT_TRACE = ((7628615194, ((ELIOT_CROSSING, 11728621869), (ELIOT_CROSSING, 7629147475))),)


def additions(traces=TRACES):
    return tuple((a, b, w) for start, steps in traces
                 for a, (w, b) in zip((start, *(n for _, n in steps)), steps))


def city_marking_matches(roads, nodes, features, crossings=(816847856, 816847858)):
    markings = [(f.get("properties", {}).get("OBJECTID"), transform(PROJECT.transform, shape(f["geometry"])))
                for f in features if f.get("geometry")]
    matches = {}
    for key in crossings:
        crossing = LineString([node_xy(nodes[n]) for n in roads[key]["nodes"]])
        matched = [(identifier, marking.intersection(crossing.buffer(1)).length)
                   for identifier, marking in markings if marking.intersects(crossing.buffer(1))]
        if not any(length > .2 for _, length in matched):
            raise ValueError(f"No city pavement markings match the reviewed crossing {key}")
        matches[str(key)] = {"crossing_m": crossing.length, "intersecting_markings": matched}
    return matches


def review_links(raw, markings, graph, *, eliot=False):
    if sha256(raw).hexdigest() != graph.jfk_source["sha256"]:
        raise ValueError("The additional traces require the reviewed JFK OSM edition")
    root = ElementTree.fromstring(raw)
    nodes = {int(n.get("id")): {"type": "node", "id": int(n.get("id")), "lat": float(n.get("lat")),
                               "lon": float(n.get("lon")), "tags": xml_tags(n)} for n in root.findall("node")}
    roads = {int(w.get("id")): {"type": "way", "id": int(w.get("id")),
                                "nodes": [int(n.get("ref")) for n in w.findall("nd")],
                                "tags": xml_tags(w)} for w in root.findall("way")}
    links = additions(ELIOT_TRACE if eliot else TRACES)
    used = {way for _, _, way in links}
    area = unary_union([LineString([node_xy(nodes[a]), node_xy(nodes[b])]) for a, b, _ in links]).buffer(8)
    obstacles = [w for w in roads.values() if boundary_way(w) and len(w["nodes"]) > 1
                 and LineString([node_xy(nodes[n]) for n in w["nodes"]]).intersects(area)]
    ways = [roads[w] for w in sorted(used)]
    points = {n for w in [*ways, *obstacles] for n in w["nodes"]}
    marks = json.loads(markings)["features"]
    matches = city_marking_matches(roads, nodes, marks, (ELIOT_CROSSING,)) if eliot else city_marking_matches(roads, nodes, marks)
    data = {"source_sha256": graph.jfk_source["sha256"], "base_graph": graph.version,
            "ways": ways, "nodes": [nodes[n] for n in sorted(points)], "obstacles": obstacles,
            "markings_sha256": sha256(markings).hexdigest(), "marking_matches": matches}
    extend_links(graph, data, eliot=eliot)
    return data


def extend_links(graph, data, *, eliot=False):
    if data["base_graph"] != graph.version or data["source_sha256"] != graph.jfk_source["sha256"]:
        raise ValueError("The detour traces were reviewed with a different map edition")
    nodes = dict(graph.nodes)
    ways = dict(graph.ways)
    source_ways = {w["id"]: w for w in data["ways"]}
    for node in data["nodes"]:
        earlier = nodes.setdefault(node["id"], node)
        if node_xy(node) != node_xy(earlier):
            raise ValueError("An existing sidewalk node moved")
    for way in [*data["ways"], *data["obstacles"]]:
        ways.setdefault(way["id"], way)
    arcs = [(a.start, a.end, {"way": a.way, "weight": a.meters,
                             "step_free_unverified": a.step_free_unverified}) for a in graph.arcs]
    traces = ELIOT_TRACE if eliot else TRACES
    if eliot and len(data["marking_matches"][str(ELIOT_CROSSING)]["intersecting_markings"]) < 3:
        raise ValueError("The JFK crossing needs corroborating city markings")
    for start, steps in traces:
        if start not in graph.vertices or steps[-1][1] not in graph.vertices:
            raise ValueError("A detour trace lost its verified connection")
    links = additions(traces)
    for a, b, key in links:
        original, way = source_ways[key], ways[key]
        chain = original["nodes"]
        if (not (walkable(original["tags"]) and walkable(way["tags"]))
                or chain.count(a) != 1 or chain.count(b) != 1 or abs(chain.index(a) - chain.index(b)) != 1
                or tuple(sorted((a, b))) in graph.physical or not all(safe_node(nodes[n].get("tags", {})) for n in (a, b))):
            raise ValueError("A detour edge needs a new review")
        if any(tags.get("footway") == "crossing" and tags.get("crossing:markings") != "zebra"
               for tags in (way["tags"], original["tags"])):
            raise ValueError("An added crossing must be a mapped zebra crossing")
        if eliot and any((tags.get("foot"), tags.get("crossing"), tags.get("crossing:markings"))
                         != ("designated", "traffic_signals", "ladder") for tags in (way["tags"], original["tags"])):
            raise ValueError("The JFK crossing needs marked, signalized pedestrian use")
        attributes = {"way": key, "weight": math.dist(node_xy(nodes[a]), node_xy(nodes[b])),
                      "step_free_unverified": True}
        arcs.extend(((a, b, attributes), (b, a, attributes)))
    merged = CambridgeGraph(components=({"elements": [*nodes.values(), *ways.values()], "bounds": graph.bounds}, arcs))
    if merged.arcs[:len(graph.arcs)] != graph.arcs or any(a.restricted or a.stairs for a in merged.arcs[len(graph.arcs):]):
        raise ValueError("A detour edge conflicts with a mapped obstruction")
    for name in ("reviewed_native_version", "reviewed_crosswalk_arcs", "reviewed_visual_walks", "reviewed_visual_buildings",
                 "jfk_view_center", "jfk_source", "jfk_background"):
        setattr(merged, name, getattr(graph, name))
    merged.jfk_arcs = graph.jfk_arcs | set(range(len(graph.arcs), len(arcs)))
    merged.jfk_visual_walks = [*graph.jfk_visual_walks, *((way, a, b) for a, b, way in links)]
    merged.jfk_frontage_arcs = frozenset(i for pair in FRONTAGE_PAIRS for i in merged.physical[tuple(sorted(pair))]
                                         if merged.arcs[i].way == FRONTAGE_WAY)
    if len(merged.jfk_frontage_arcs) != 4:
        raise ValueError("The reviewed frontage needs both original directed pairs")
    return merged


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("crosswalks", "jfk", "osm", "markings", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--base-detour", type=Path, help="Add the Eliot House crossing to this existing JFK detour patch")
    args = parser.parse_args()
    base = extend_jfk(load_reviewed_graph(args.crosswalks), args.jfk)
    if args.base_detour:
        base = extend_links(base, json.loads(args.base_detour.read_bytes()))
    patch = review_links(args.osm.read_bytes(), args.markings.read_bytes(), base, eliot=bool(args.base_detour))
    args.output.write_text(json.dumps(patch, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(patch["marking_matches"])
