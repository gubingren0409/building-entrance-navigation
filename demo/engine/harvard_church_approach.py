"""Append the reviewed Church Street connection to the Garden Street sidewalk."""

import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path
from xml.etree import ElementTree

from shapely.geometry import LineString
from shapely.ops import unary_union

from harvard_graph import CambridgeGraph, EPS
from harvard_jfk_extension import boundary_way, node_xy, safe_node, walkable, xml_tags


CHURCH_START = 13125022387
GARDEN_SEAM = 12943813460
CHAIN = {816789333: (CHURCH_START, 7628612179), 673734317: (7628612179, 7628615020),
         816789331: (7628615020, 6309394739), 944265412: (6309394739, 5006182992),
         511870819: (5006182992, 61324407), 1442497579: (61324407, 13125022381),
         939125652: (13125022381, GARDEN_SEAM)}
CROSSINGS = frozenset({673734317, 511870819, 1442497579})
SOURCE_SHA256 = "3e1810f98b9bd53688b373a96b498688398f0b109d97114be1135f6db3ad34bb"
PATCH_SHA256 = "f3716db5eb274a776f5359cdeb42eadf56cc670b1881caf8b46248625f604ba5"


def expected_edges(ways):
    segments = []
    for key, (start, end) in CHAIN.items():
        road = ways[key]
        tags = road["tags"]
        if key == 939125652 and tags.get("highway") == "footway" and "footway" not in tags:
            tags = {**tags, "footway": "sidewalk"}
        if not walkable(tags) or (key in CROSSINGS and (
            tags.get("footway") != "crossing" or tags.get("crossing:markings") not in {"yes", "zebra", "lines", "ladder"}
        )) or (key not in CROSSINGS and tags.get("footway") != "sidewalk"):
            raise ValueError("The reviewed Church route tags changed")
        chain = road["nodes"]
        first, last = chain.index(start), chain.index(end)
        sequence = chain[first:last + 1] if first < last else list(reversed(chain[last:first + 1]))
        segments.extend((key, u, v) for u, v in zip(sequence, sequence[1:]))
    return segments


class ChurchApproachGraph(CambridgeGraph):
    def __init__(self, base, components):
        self.base_origin_graph = base
        super().__init__(components=components)

    def bind(self, x, y, *, endpoint_tolerance=EPS):
        origin = self.base_origin_graph.bind(x, y, endpoint_tolerance=endpoint_tolerance)
        return origin if origin is not None else super().bind(x, y, endpoint_tolerance=endpoint_tolerance)


def load_church_approach(base, path):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != PATCH_SHA256:
        raise ValueError("Unreviewed Church sidewalk approach map")
    patch = json.loads(raw)
    reviewed_ways = {road["id"]: road for road in patch["ways"]}
    segments = expected_edges(reviewed_ways)
    vertices = {node for _, u, v in segments for node in (u, v)}
    if vertices & base.vertices != {GARDEN_SEAM}:
        raise ValueError("The Church sidewalk approach requires the exact Garden Street join")
    nodes, ways = dict(base.nodes), dict(base.ways)
    for row in patch["nodes"]:
        existing = nodes.setdefault(row["id"], row)
        if node_xy(existing) != node_xy(row):
            raise ValueError("The Church sidewalk approach has conflicting node coordinates")
    for row in (*patch["ways"], *patch["obstacles"]):
        existing = ways.setdefault(row["id"], row)
        if row["id"] in CHAIN:
            # The native Garden sidewalk has an additional bicycle permission.
            # Retain it and check all the tags that describe this walking route.
            compatible_tags = (existing["tags"] == {**row["tags"], "bicycle": "permissive"}
                               if row["id"] == 939125652 else False)
            if row["nodes"] != existing["nodes"] or (row["tags"] != existing["tags"] and not compatible_tags):
                raise ValueError("A Church sidewalk way differs from its reviewed geometry")

    arcs = [(arc.start, arc.end, {"way": arc.way, "weight": arc.meters,
                                  "step_free_unverified": arc.step_free_unverified}) for arc in base.arcs]
    for key, u, v in segments:
        if not all(safe_node(nodes[n].get("tags", {})) for n in (u, v)) or (min(u, v), max(u, v)) in base.physical:
            raise ValueError("A restricted or duplicate edge interrupts the Church approach")
        info = {"way": key, "weight": dist(node_xy(nodes[u]), node_xy(nodes[v])), "step_free_unverified": True}
        arcs.extend(((u, v, info), (v, u, info)))
    bounds = dict(base.bounds)
    for axis in ("lat", "lon"):
        values = [nodes[n][axis] for n in vertices]
        bounds["min" + axis] = min(bounds["min" + axis], *values)
        bounds["max" + axis] = max(bounds["max" + axis], *values)
    graph = ChurchApproachGraph(base, ({"elements": [*nodes.values(), *ways.values()], "bounds": bounds}, arcs))
    offset = len(base.arcs)
    if graph.arcs[:offset] != base.arcs or any(arc.restricted or arc.stairs for arc in graph.arcs[offset:]):
        raise ValueError("The Church sidewalk approach conflicts with a mapped restriction or obstacle")
    # Preserve reviewed overlays without overwriting the graph structures rebuilt above.
    for key, value in vars(base).items():
        if not hasattr(graph, key):
            setattr(graph, key, value)
    graph.church_arcs = frozenset(range(offset, len(graph.arcs)))
    graph.church_walks = segments
    return graph


def make_patch(raw):
    if sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unexpected OSM snapshot for the reviewed Church sidewalk")
    source = ElementTree.fromstring(raw)
    nodes = {int(n.get("id")): {"type": "node", "id": int(n.get("id")), "lat": float(n.get("lat")),
                                "lon": float(n.get("lon")), "tags": xml_tags(n)} for n in source.findall("node")}
    ways = {int(w.get("id")): {"type": "way", "id": int(w.get("id")), "nodes": [int(n.get("ref")) for n in w.findall("nd")],
                               "tags": xml_tags(w)} for w in source.findall("way")}
    footprint = unary_union([LineString([node_xy(nodes[u]), node_xy(nodes[v])]) for _, u, v in expected_edges(ways)]).buffer(8)
    obstacles = [way for way in ways.values() if boundary_way(way) and len(way["nodes"]) > 1
                 and all(node in nodes for node in way["nodes"])
                 and LineString([node_xy(nodes[n]) for n in way["nodes"]]).intersects(footprint)]
    selected = [ways[key] for key in CHAIN]
    needed = {n for way in (*selected, *obstacles) for n in way["nodes"]}
    return {"osm_sha256": SOURCE_SHA256, "ways": selected, "obstacles": obstacles, "nodes": [nodes[n] for n in sorted(needed)]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("osm", type=Path)
    cli.add_argument("output", type=Path)
    options = cli.parse_args()
    patch = make_patch(options.osm.read_bytes())
    with options.output.open("x", encoding="utf8") as handle:
        handle.write(json.dumps(patch, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
