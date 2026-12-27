"""Optional eastward river approach to a single reviewed campus street vertex."""
from hashlib import sha256
import json
from math import dist

from harvard_graph import CambridgeGraph, EPS
from harvard_jfk_extension import node_xy, safe_node, walkable
from harvard_memorial_coverage import JFK_MAP, WAY as RIVER_WAY


START = 7629147477
SEAM = 12132822862
CROSSINGS = frozenset({354210195, 816847843, 816847824, 816847827, 816847826, 1279198102})
EXCLUDED_WAYS = frozenset({947048958, 816816414, 816847849, 843886549, 1263862544, 817464473})
REVIEWED_PATCH = "ec87600a14a46bc4845dd17481996d48eae445783b35f34235dab26d5ba2a83f"


class EastRiverGraph(CambridgeGraph):
    def __init__(self, base, components):
        self.base_origin_graph = base
        super().__init__(components=components)

    def bind(self, x, y, *, endpoint_tolerance=EPS):
        old = self.base_origin_graph.bind(x, y, endpoint_tolerance=endpoint_tolerance)
        if old is not None:
            return old
        return super().bind(x, y, endpoint_tolerance=endpoint_tolerance)

    def toward_seam(self, start):
        if start.node is not None:
            index = self.east_river_nodes.get(start.node)
        else:
            index = next((self.east_river_forward_index[i] for _, _, i in start.seeds
                          if i in self.east_river_forward_index), None)
        return self.east_river_forward[index:] if index is not None else ()


def assemble(base, patch):
    if patch["base_graph"] != base.version or patch["osm_sha256"] != JFK_MAP:
        raise ValueError("East river approach was reviewed against a different graph")
    route = patch["route"]
    way_ids = patch["ways_along_route"]
    if (len(route) != len(way_ids) + 1 or route[0] != START or route[-1] != SEAM
            or len(set(route)) != len(route) or set(route).intersection(base.vertices) != {SEAM}
            or set(way_ids).intersection(EXCLUDED_WAYS)):
        raise ValueError("East river approach must attach to campus at the single reviewed exterior vertex")
    roads = {row["id"]: row for row in patch["ways"]}
    observed = {row["id"]: row for row in patch["nodes"]}
    ways, nodes = dict(base.ways), dict(base.nodes)
    for node_id, row in observed.items():
        prior = nodes.setdefault(node_id, row)
        if node_xy(prior) != node_xy(row):
            raise ValueError("East river map coordinates conflict with the existing map")
    for row in [*patch["ways"], *patch["obstacles"]]:
        ways.setdefault(row["id"], row)
    marked = {int(key) for key, ids in patch["city_crosswalk_markings"].items() if len(set(ids)) >= 3}
    used = {key for key in way_ids if roads[key]["tags"].get("footway") == "crossing"}
    if used != marked or used != CROSSINGS:
        raise ValueError("East river access requires the six reviewed crossings")

    existing = [(arc.start, arc.end, {"way": arc.way, "weight": arc.meters,
                                      "step_free_unverified": arc.step_free_unverified}) for arc in base.arcs]
    appended, visuals = [], []
    for u, v, key in zip(route[:-1], route[1:], way_ids, strict=True):
        way = roads[key]
        chain = way["nodes"]
        if (not walkable(way["tags"]) or not walkable(ways[key]["tags"])
                or chain.count(u) != 1 or chain.count(v) != 1 or abs(chain.index(u) - chain.index(v)) != 1
                or not all(safe_node(layer[i].get("tags", {})) for layer in (nodes, observed) for i in (u, v))
                or tuple(sorted((u, v))) in base.physical):
            raise ValueError("Unsupported or duplicate edge in the east river approach")
        attrs = {"way": key, "weight": dist(node_xy(nodes[u]), node_xy(nodes[v])), "step_free_unverified": True}
        appended.extend(((u, v, attrs), (v, u, attrs)))
        visuals.append((key, u, v))
    merged = EastRiverGraph(base, ({"elements": [*nodes.values(), *ways.values()], "bounds": base.bounds},
                                  existing + appended))
    offset = len(existing)
    if merged.arcs[:offset] != base.arcs or any(a.restricted or a.stairs for a in merged.arcs[offset:]):
        raise ValueError("East river approach conflicts with the mapped obstacles or original edges")
    for name in ("reviewed_native_version", "reviewed_crosswalk_arcs", "reviewed_visual_walks",
                 "reviewed_visual_buildings", "jfk_view_center", "jfk_source", "jfk_frontage_arcs"):
        setattr(merged, name, getattr(base, name))
    merged.east_river_arcs = frozenset(range(offset, len(merged.arcs)))
    merged.east_river_forward = tuple(range(offset, len(merged.arcs), 2))
    merged.east_river_forward_index = {edge: i for i, edge in enumerate(merged.east_river_forward)}
    merged.east_river_nodes = {node: i for i, node in enumerate(route[:-1])}
    river_segments = [(u, v) for key, u, v in visuals if key == RIVER_WAY]
    merged.east_river_focus = [merged.positions[n] for n in
                               (river_segments[0][0], *(v for _, v in river_segments))]
    merged.jfk_arcs = base.jfk_arcs | merged.east_river_arcs
    merged.jfk_visual_walks = [*base.jfk_visual_walks, *visuals]
    merged.jfk_background = [*base.jfk_background, *patch["map_context"]]
    return merged


def load_east_river(base, path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != REVIEWED_PATCH:
        raise ValueError("Unreviewed east river map patch")
    return assemble(base, json.loads(raw))
