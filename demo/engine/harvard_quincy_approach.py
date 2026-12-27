"""Optional mapped Quincy Street approach to the reviewed Solomon sidewalk join."""

from hashlib import sha256
import json
from math import dist
from pathlib import Path
from xml.etree import ElementTree

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from harvard_graph import CambridgeGraph, EPS, Start
from harvard_jfk_extension import boundary_way, context_type, node_xy, safe_node, walkable, xml_tags
from harvard_quincy_sidewalk_review import EAST_SIDE, NORTH_WEST, WEST_SIDE, load_pedestrian_graph
from harvard_street_join import NATIVE_VERSION


SOLOMON_SIDEWALK = 345507513
CROSSINGS = frozenset({817122352, 817122358, 942014672, 817122360, 817122378, 817122368})
REVIEWED_PATCH = "540f261c175c44e2f5aa274b1ead8491dd19f360c1b0af13208e49f4f2e3cd8a"


def valid_footway(tags):
    kind = tags.get("footway")
    if kind not in {"sidewalk", "crossing", "traffic_island"} or not walkable({
        **tags, "footway": "sidewalk" if kind == "traffic_island" else kind
    }):
        return False
    return kind != "crossing" or (
        tags.get("crossing") in {"traffic_signals", "marked", "uncontrolled"}
        and tags.get("crossing:markings") in {"yes", "zebra", "lines", "ladder"}
    )


class QuincyApproachGraph(CambridgeGraph):
    def __init__(self, base, components):
        self.base_origin_graph = base
        super().__init__(components=components)

    def bind(self, x, y, *, endpoint_tolerance=EPS):
        origin = self.base_origin_graph.bind(x, y, endpoint_tolerance=endpoint_tolerance)
        if origin is not None:
            return origin
        return super().bind(x, y, endpoint_tolerance=endpoint_tolerance)


def assemble(base, patch):
    if patch["native_review"] != NATIVE_VERSION or getattr(base, "reviewed_native_version", base.version) != NATIVE_VERSION:
        raise ValueError("The Quincy approach requires the reviewed Harvard street graph")
    segments = [tuple(item) for item in patch["segments"]]
    if not segments or len({tuple(sorted((u, v))) for u, v, _ in segments}) != len(segments):
        raise ValueError("Duplicate physical sidewalk segment")
    endpoints = {node for u, v, _ in segments for node in (u, v)}
    if endpoints.intersection(base.vertices) != {SOLOMON_SIDEWALK} or NORTH_WEST not in endpoints:
        raise ValueError("The Quincy approach must meet the existing graph at Solomon Gate's exterior sidewalk")
    roads = {way["id"]: way for way in patch["ways"]}
    used_crossings = {way for _, _, way in segments if roads[way]["tags"].get("footway") == "crossing"}
    if used_crossings != CROSSINGS or not {WEST_SIDE, EAST_SIDE} <= {way for _, _, way in segments}:
        raise ValueError("The approach requires both reviewed sides and all reviewed pedestrian crossings")
    nodes, ways = dict(base.nodes), dict(base.ways)
    for row in patch["nodes"]:
        old = nodes.setdefault(row["id"], row)
        if node_xy(old) != node_xy(row):
            raise ValueError("Quincy sidewalk coordinates conflict with the existing map")
    for row in [*patch["ways"], *patch["obstacles"]]:
        ways.setdefault(row["id"], row)
    existing = [(arc.start, arc.end, {"way": arc.way, "weight": arc.meters,
                                      "step_free_unverified": arc.step_free_unverified}) for arc in base.arcs]
    appended = []
    for u, v, key in segments:
        road, old = roads[key], ways[key]
        if not all(valid_footway(way["tags"]) and any({u, v} == {a, b}
                   for a, b in zip(way["nodes"], way["nodes"][1:])) for way in (road, old)):
            raise ValueError("Use only consecutive vertices on an explicitly walkable Quincy link")
        if not all(safe_node(nodes[node].get("tags", {})) for node in (u, v)):
            raise ValueError("A restricted node interrupts the Quincy approach")
        spec = {"way": key, "weight": dist(node_xy(nodes[u]), node_xy(nodes[v])), "step_free_unverified": True}
        appended.extend(((u, v, spec), (v, u, spec)))

    bounds = dict(base.bounds)
    for node in endpoints:
        point = nodes[node]
        bounds["minlat"] = min(bounds["minlat"], point["lat"])
        bounds["maxlat"] = max(bounds["maxlat"], point["lat"])
        bounds["minlon"] = min(bounds["minlon"], point["lon"])
        bounds["maxlon"] = max(bounds["maxlon"], point["lon"])
    graph = QuincyApproachGraph(base, ({"elements": [*nodes.values(), *ways.values()], "bounds": bounds},
                                      existing + appended))
    offset = len(existing)
    if graph.arcs[:offset] != base.arcs or any(arc.restricted or arc.stairs for arc in graph.arcs[offset:]):
        raise ValueError("The Quincy approach conflicts with an existing arc or obstacle")
    for attr in (
        "reviewed_native_version", "reviewed_crosswalk_arcs", "reviewed_visual_walks", "reviewed_visual_buildings",
        "jfk_view_center", "jfk_source", "jfk_frontage_arcs", "jfk_background", "jfk_arcs", "jfk_visual_walks",
        "east_river_arcs", "east_river_forward", "east_river_forward_index", "east_river_nodes", "east_river_focus",
    ):
        if hasattr(base, attr):
            setattr(graph, attr, getattr(base, attr))
    if hasattr(base, "toward_seam"):
        graph.toward_seam = base.toward_seam
    graph.quincy_arcs = frozenset(range(offset, len(graph.arcs)))
    graph.quincy_walks = [(key, u, v) for u, v, key in segments]
    graph.quincy_context = patch["map_context"]
    graph.quincy_focus = [graph.positions[node] for node in sorted(endpoints)]
    return graph


def load_quincy_approach(base, path):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != REVIEWED_PATCH:
        raise ValueError("Unreviewed Quincy approach map patch")
    return assemble(base, json.loads(raw))


def make_patch(raw):
    """Select the two independently reviewed approach paths from the small OSM snapshot."""
    candidate, _ = load_pedestrian_graph(raw)
    new_start = Start(candidate.positions[NORTH_WEST], NORTH_WEST, (), 0)
    paths = [candidate.search(new_start, {SOLOMON_SIDEWALK}, blocked, astar=True)
             for blocked in (frozenset(), frozenset(candidate.by_way[WEST_SIDE]))]
    if any(path is None for path in paths):
        raise ValueError("The two reviewed Quincy routes are no longer connected")
    selected = sorted({(min(arc.start, arc.end), max(arc.start, arc.end), arc.way)
                       for path in paths for index in path.edges for arc in (candidate.arcs[index],)})
    chosen = {key for _, _, key in selected}
    layer = ElementTree.fromstring(raw)
    nodes = {int(n.get("id")): {"type": "node", "id": int(n.get("id")), "lat": float(n.get("lat")),
                                "lon": float(n.get("lon")), "tags": xml_tags(n)} for n in layer.iterfind("node")}
    all_ways = {int(w.get("id")): {"type": "way", "id": int(w.get("id")),
                                  "nodes": [int(n.get("ref")) for n in w.iterfind("nd")],
                                  "tags": xml_tags(w)} for w in layer.iterfind("way")}
    approach = unary_union([LineString([node_xy(nodes[u]), node_xy(nodes[v])]) for u, v, _ in selected])
    review_area, context_area = approach.buffer(10), approach.buffer(38)
    obstacles, context = [], []
    for way in all_ways.values():
        kind, is_obstacle = context_type(way), boundary_way(way)
        if not kind and not is_obstacle:
            continue
        if len(way["nodes"]) < 2 or not all(node in nodes for node in way["nodes"]):
            continue
        points = [node_xy(nodes[node]) for node in way["nodes"]]
        line = LineString(points)
        if is_obstacle and line.intersects(review_area):
            obstacles.append(way)
        if kind and line.intersects(context_area):
            outline = Polygon(points) if kind in {"building", "green"} else None
            context.append([way["id"], kind, points, way["tags"].get("name", ""),
                            list(outline.representative_point().coords[0]) if outline else None])
    ways = [all_ways[key] for key in sorted(chosen)]
    node_ids = {node for way in ways + obstacles for node in way["nodes"]}
    return {"native_review": NATIVE_VERSION, "osm_sha256": sha256(raw).hexdigest(),
            "segments": selected, "ways": ways, "obstacles": obstacles, "nodes": [nodes[i] for i in sorted(node_ids)],
            "map_context": context,
            "street_distances_m": [path.meters for path in paths]}
