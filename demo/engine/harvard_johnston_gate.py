"""Reviewed Johnston Gate crossing, including the recessed entrance."""
from dataclasses import dataclass

from shapely.geometry import LineString, Point, Polygon

from harvard_graph import DENIED
from harvard_street_join import NATIVE_VERSION
from harvard_wadsworth_gate import GateCrossing


NAME = "Johnston Gate"
TARGET = "johnston_gate"
IDENTITY_URL = "https://news.harvard.edu/gazette/story/2017/08/the-gates-that-frame-harvard-yard/"
POI = 152
NODES = (688404539, 8699773897, 688404542)
WALKWAYS = (1330780770, 31090310)
GATE_WAY = 939125650
GATE_FRONTAGE = (631506278, 11016320801, 8699773897, 11016320802, 631506134)
ALIGNMENT_ROUNDING_M = .0001


@dataclass(frozen=True)
class JohnstonCrossing(GateCrossing):
    recess: Polygon
    yard_crossing: tuple

    def public_record(self):
        return {"osm_ways": WALKWAYS, "ordered_osm_nodes": NODES, "physical_gate_way": GATE_WAY,
                "campus_map_path": 37023, "length_m": self.meters, "campus_map_gate": POI,
                "yard_polygon_crossing": self.yard_crossing, "physical_gate": self.points[1]}


def reviewed_johnston(graph, yard):
    if yard is None or getattr(graph, "reviewed_native_version", None) != NATIVE_VERSION:
        return None
    outside, gate, inside = NODES
    ways = [graph.ways.get(way) for way in (*WALKWAYS, GATE_WAY)]
    if not all(ways) or not {outside, inside} <= graph.vertices or not set(GATE_FRONTAGE).issubset(graph.positions):
        return None
    entry_way, inside_way, gate_way = ways
    if (tuple(entry_way["nodes"]) != (outside, gate) or tuple(inside_way["nodes"][:2]) != (gate, inside)
            or tuple(gate_way["nodes"]) != GATE_FRONTAGE or gate_way["tags"].get("barrier") != "gate"):
        return None
    gate_tags = graph.nodes[gate].get("tags", {})
    if gate_tags.get("barrier") != "gate" or gate_tags.get("name") != NAME:
        return None
    if any(w["tags"].get("highway") != "footway" or w["tags"].get("oneway:foot") not in (None, "no")
           for w in ways[:2]):
        return None
    all_tags = [w["tags"] for w in ways] + [graph.nodes[n].get("tags", {}) for n in NODES]
    if any(tags.get("foot", tags.get("access")) in DENIED for tags in all_tags):
        return None

    points = tuple(graph.positions[node] for node in NODES)
    frontage = [graph.positions[node] for node in GATE_FRONTAGE]
    outside_point, gate_point, inside_point = map(Point, points)
    if yard.covers(outside_point) or not all(yard.contains(p) for p in (gate_point, inside_point)):
        return None
    line = LineString(points)
    yard_crossing = line.intersection(yard.boundary)
    if yard_crossing.geom_type != "Point" or not line.intersection(LineString(frontage)).equals(gate_point):
        return None
    # The OSM area joins the two posts across the mouth of a recess. The
    # named gate lies behind that chord, on the mapped curved gate frontage.
    recess = Polygon(frontage)
    mouth = LineString((frontage[0], frontage[-1]))
    if (not recess.is_valid or not mouth.intersection(line).equals_exact(yard_crossing, ALIGNMENT_ROUNDING_M)
            or not recess.buffer(ALIGNMENT_ROUNDING_M).covers(LineString([yard_crossing, gate_point]))):
        return None
    if any(line.relate_pattern(graph.obstacles[i], "T********") for i in graph.obstacle_index.query(line)):
        return None
    for i in graph.boundary_index.query(line):
        contact = line.intersection(graph.boundaries[i])
        if not contact.is_empty and not contact.equals(gate_point):
            return None
    overlapping = frozenset(int(i) for i in graph.index.query(line)
                            if line.intersection(graph.segments[i]).length > .001)
    return JohnstonCrossing(points, line.length, overlapping, recess, tuple(yard_crossing.coords[0]))
