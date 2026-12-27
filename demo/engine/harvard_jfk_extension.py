"""Integrate just the two reviewed inland JFK links with the Cambridge graph."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from xml.etree import ElementTree

from shapely.geometry import LineString
from shapely.ops import unary_union

from harvard_graph import CambridgeGraph, DENIED, PROJECT


APPROACHES = {7628615195: 7896230950, 7628877404: 9095124204}
BLOCKED_WAYS = {947048958, 1263862544, 1006227311}
INLAND_CROSSING = 843886535
CROSSING_CHAIN = (11964409901, 11964409904, 7629147520, 11964409903, 11964409900)
MAP_BARRIERS = {"wall", "fence", "hedge", "retaining_wall"}


def walkable(tags):
    foot = tags.get("foot", tags.get("access"))
    return ((tags.get("highway") == "footway" and tags.get("footway") in {"crossing", "sidewalk"}
             or tags.get("highway") == "cycleway" and tags.get("foot") == "designated")
            and foot not in DENIED and tags.get("layer", "0") == "0"
            and tags.get("oneway:foot", tags.get("oneway", "no")) == "no"
            and not any(tags.get(key) for key in ("foot:conditional", "access:conditional", "foot:forward", "foot:backward"))
            and all(tags.get(key, "no") == "no" for key in ("indoor", "tunnel", "bridge", "conveying")))


def safe_node(tags):
    return (tags.get("barrier") in {None, "kerb"} and tags.get("foot", tags.get("access")) not in DENIED
            and not any(tags.get(key) for key in ("foot:conditional", "access:conditional", "layer")))


def node_xy(node):
    return PROJECT.transform(node["lon"], node["lat"])


def xml_tags(element):
    return {tag.get("k"): tag.get("v") for tag in element.findall("tag")}


def boundary_way(way):
    tags = way["tags"]
    return (tags.get("building") or tags.get("barrier") in MAP_BARRIERS
            or tags.get("access") in DENIED and not tags.get("highway"))


def context_type(way):
    tags = way["tags"]
    closed = len(way["nodes"]) > 3 and way["nodes"][0] == way["nodes"][-1]
    if closed and tags.get("building"):
        return "building"
    if closed and (tags.get("leisure") in {"park", "garden"} or tags.get("landuse") in {"grass", "meadow"}):
        return "green"
    if tags.get("highway") in {"primary", "secondary", "tertiary", "residential", "unclassified"}:
        return "street"
    return None


def review_patch(raw, review, fetch, crossing_review=None):
    if (sha256(raw).hexdigest() != fetch["sha256"] or fetch["status"] != 200
            or not fetch["url"].startswith("https://api.openstreetmap.org/api/0.6/map?bbox=")):
        raise ValueError("Unexpected source for the JFK OSM snapshot")
    source = ElementTree.fromstring(raw)
    nodes = {int(n.get("id")): {"id": int(n.get("id")), "type": "node", "lat": float(n.get("lat")),
                               "lon": float(n.get("lon")), "tags": xml_tags(n)} for n in source.findall("node")}
    ways = {int(w.get("id")): {"id": int(w.get("id")), "type": "way", "nodes": [int(n.get("ref")) for n in w.findall("nd")],
                              "tags": xml_tags(w)} for w in source.findall("way")}
    crossing = []
    if crossing_review:
        if crossing_review["snapshot_sha256"] != fetch["sha256"]:
            raise ValueError("The crossing and approach sources differ")
        way = ways[INLAND_CROSSING]
        expected = crossing_review["new_ways"][str(INLAND_CROSSING)]
        if ((way["nodes"], way["tags"]) != (expected["nodes"], expected["tags"])
                or list(reversed(way["nodes"])) != list(CROSSING_CHAIN) or way["tags"].get("crossing:markings") != "zebra"):
            raise ValueError("The separately reviewed inland junction changed")
        for n in CROSSING_CHAIN:
            snapshot = crossing_review["new_nodes"].get(str(n)) or review["nodes"][str(n)]
            if any(snapshot[field] != nodes[n][field] for field in ("lon", "lat", "tags")):
                raise ValueError(f"The inland crossing node changed: {n}")
        crossing = [{"from": u, "to": v, "way": INLAND_CROSSING,
                     "meters": math.dist(node_xy(nodes[u]), node_xy(nodes[v]))} for u, v in zip(CROSSING_CHAIN, CROSSING_CHAIN[1:])]
    used = set()
    lines = []
    for path in review["paths"]:
        for edge in path["edges"]:
            u, v, w = (edge[key] for key in ("from", "to", "way"))
            used.add(w)
            older = review["ways"][str(w)]
            if (ways[w]["nodes"], ways[w]["tags"]) != (older["nodes"], older["tags"]):
                raise ValueError(f"Review of JFK way {w} needs updating")
            for n in (u, v):
                if any(nodes[n][key] != review["nodes"][str(n)][key] for key in ("lat", "lon", "tags")):
                    raise ValueError(f"Review of JFK node {n} needs updating")
            lines.append(LineString([node_xy(nodes[u]), node_xy(nodes[v])]))
    if crossing:
        used.add(INLAND_CROSSING)
        lines.extend(LineString([node_xy(nodes[e["from"]]), node_xy(nodes[e["to"]])]) for e in crossing)
    region = unary_union(lines).buffer(8)
    obstacles = [way for way in ways.values() if boundary_way(way) and len(way["nodes"]) > 1
                 and LineString([node_xy(nodes[n]) for n in way["nodes"]]).intersects(region)]
    selected = [ways[key] for key in sorted(used)]
    vicinity = unary_union(lines).buffer(65)
    context = [{"id": way["id"], "type": kind, "name": way["tags"].get("name", ""), "nodes": way["nodes"]}
               for way in ways.values() if (kind := context_type(way)) and len(way["nodes"]) > 1
               and LineString([node_xy(nodes[n]) for n in way["nodes"]]).intersects(vicinity)]
    needed = {node for way in (*selected, *obstacles) for node in way["nodes"]}
    return {"source": fetch, "runtime_graph_version": review["runtime_graph_version"], "paths": review["paths"],
            "nodes": [nodes[n] for n in sorted(needed)], "ways": selected, "obstacles": obstacles, "crossing": crossing,
            "context": [[way["id"], way["type"], [node_xy(nodes[n]) for n in way["nodes"]], way["name"], None]
                        for way in context]}


def extend_jfk(base, path):
    patch = json.loads(Path(path).read_bytes())
    if patch["runtime_graph_version"] != base.version:
        raise ValueError("JFK connections were reviewed against another base graph")
    nodes = dict(base.nodes)
    for node in patch["nodes"]:
        key = node["id"]
        if key in nodes and node_xy(nodes[key]) != node_xy(node):
            raise ValueError(f"Old and reviewed JFK positions differ at {key}")
        nodes.setdefault(key, node)
    roads = {road["id"]: road for road in patch["ways"]}
    reviewed_nodes = {node["id"]: node for node in patch["nodes"]}
    ways = dict(base.ways)
    for way in (*patch["ways"], *patch["obstacles"]):
        ways.setdefault(way["id"], way)
    if len(patch["paths"]) != len(APPROACHES) or {p["seed"]: p["shared_runtime_node"] for p in patch["paths"]} != APPROACHES:
        raise ValueError("Unreviewed JFK termini")

    arcs = [(edge.start, edge.end, {"way": edge.way, "weight": edge.meters,
                                   "step_free_unverified": edge.step_free_unverified}) for edge in base.arcs]
    occupied = set(base.physical)
    new_visual = []
    def attach(trace, start, attachment):
        previous = start
        for edge in trace:
            u, v, key = (edge[field] for field in ("from", "to", "way"))
            way = roads[key]
            chain = way["nodes"]
            if (u != previous or u in base.vertices or (v in base.vertices and v != attachment)
                    or key in BLOCKED_WAYS or not walkable(way["tags"]) or not walkable(ways[key]["tags"])
                    or chain.count(u) != 1 or chain.count(v) != 1 or abs(chain.index(v) - chain.index(u)) != 1
                    or not all(safe_node(row[n].get("tags", {})) for n in (u, v) for row in (nodes, reviewed_nodes))):
                raise ValueError(f"Unsafe or disconnected reviewed JFK edge {u}, {v}")
            if tuple(sorted((u, v))) in occupied:
                raise ValueError("Duplicate or legacy shortcut in the JFK extension")
            occupied.add(tuple(sorted((u, v))))
            distance = math.dist(node_xy(nodes[u]), node_xy(nodes[v]))
            if distance <= 0 or not math.isclose(distance, edge["meters"], abs_tol=1e-5):
                raise ValueError("Unverified JFK edge distance")
            attributes = {"way": key, "weight": distance, "step_free_unverified": True}
            arcs.extend(((u, v, attributes), (v, u, attributes)))
            new_visual.append((key, u, v))
            previous = v
        if previous != attachment:
            raise ValueError("Reviewed JFK trace does not connect")

    for approach in patch["paths"]:
        seed = approach["seed"]
        attachment = approach["shared_runtime_node"]
        if seed in base.vertices or attachment not in base.vertices:
            raise ValueError("JFK attachment is not a documented shared base vertex")
        attach(approach["edges"], seed, attachment)

    crossing = patch.get("crossing", [])
    if crossing:
        interior = [{e["from"] for e in approach["edges"][1:]} for approach in patch["paths"]]
        approaches = set().union(*interior)
        if (tuple([crossing[0]["from"], *(e["to"] for e in crossing)]) != CROSSING_CHAIN
                or any(e["way"] != INLAND_CROSSING for e in crossing)
                or not any(CROSSING_CHAIN[0] in s and CROSSING_CHAIN[-1] not in s for s in interior)
                or not any(CROSSING_CHAIN[-1] in s and CROSSING_CHAIN[0] not in s for s in interior)
                or approaches.intersection(CROSSING_CHAIN[1:-1])):
            raise ValueError("The inland crossing does not connect just the two reviewed JFK paths")
        attach(crossing, CROSSING_CHAIN[0], CROSSING_CHAIN[-1])

    graph = CambridgeGraph(components=({"elements": [*nodes.values(), *ways.values()], "bounds": base.bounds}, arcs))
    if graph.arcs[:len(base.arcs)] != base.arcs:
        raise ValueError("JFK extension would change an existing arc")
    if not all(not edge.restricted and not edge.stairs and edge.step_free_unverified for edge in graph.arcs[len(base.arcs):]):
        raise ValueError("JFK approach intersects a mapped obstruction or lacks the expected step-free guard")
    graph.reviewed_native_version = base.reviewed_native_version
    graph.reviewed_crosswalk_arcs = base.reviewed_crosswalk_arcs
    graph.reviewed_visual_walks = base.reviewed_visual_walks
    graph.reviewed_visual_buildings = base.reviewed_visual_buildings
    graph.jfk_arcs = frozenset(range(len(base.arcs), len(arcs)))
    graph.jfk_visual_walks = new_visual
    graph.jfk_view_center = tuple(sum(graph.positions[n][axis] for n in APPROACHES) / len(APPROACHES) for axis in (0, 1))
    graph.jfk_source = patch["source"]
    graph.jfk_background = patch.get("context", ())
    return graph


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("fetch", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--crossing-review", type=Path)
    args = parser.parse_args()
    crossing = json.loads(args.crossing_review.read_bytes()) if args.crossing_review else None
    data = review_patch(args.raw.read_bytes(), json.loads(args.review.read_bytes()), json.loads(args.fetch.read_bytes()), crossing)
    args.output.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
