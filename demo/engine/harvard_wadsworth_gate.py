"""A named OSM crossing for the reviewed Wadsworth Gate winter entry."""
from dataclasses import dataclass

from shapely.geometry import LineString, Point

from harvard_graph import DENIED
from harvard_street_join import NATIVE_VERSION


NAME = "Wadsworth Gate"
TARGET = "wadsworth_gate"
IDENTITY_URL = "https://harvardplanning.emuseum.com/sites/2023/class-of-1857-gate"
WAY = 672543031
NODES = (6298024781, 8699773901, 688404499)
POI = 132


@dataclass(frozen=True)
class GateCrossing:
    points: tuple
    meters: float
    overlapping_arcs: frozenset

    def public_record(self):
        return {"osm_way": WAY, "ordered_osm_nodes": NODES, "campus_map_path": 36810,
                "length_m": self.meters, "campus_map_gate": POI}


def reviewed_wadsworth(graph, yard):
    """Check the named opening and keep its short suffix out of the base graph."""
    if yard is None or getattr(graph, "reviewed_native_version", None) != NATIVE_VERSION:
        return None
    way = graph.ways.get(WAY)
    outside, gate, inside = NODES
    if (not way or tuple(way["nodes"][:3]) != NODES or not {outside, inside} <= graph.vertices
            or gate not in graph.positions):
        return None
    markers = [way.get("tags", {}), *(graph.nodes[node].get("tags", {}) for node in NODES)]
    if (markers[0].get("highway") != "footway" or markers[0].get("oneway:foot") not in (None, "no")
            or markers[2].get("barrier") != "gate" or markers[2].get("name") != "Class of 1857 Gate"
            or any(tags.get("foot", tags.get("access")) in DENIED for tags in markers)):
        return None
    points = tuple(graph.positions[node] for node in NODES)
    outside_point, gate_point, inside_point = map(Point, points)
    if yard.covers(outside_point) or not yard.contains(inside_point):
        return None
    line = LineString(points)
    if not line.intersection(yard.boundary).equals(gate_point):
        return None
    if any(line.relate_pattern(graph.obstacles[i], "T********") for i in graph.obstacle_index.query(line)):
        return None
    # The mapped fence may meet only the vertex tagged as this exact gate.
    for i in graph.boundary_index.query(line):
        touch = line.intersection(graph.boundaries[i])
        if not touch.is_empty and not touch.equals(gate_point):
            return None
    overlapping = frozenset(int(i) for i in graph.index.query(line)
                            if line.intersection(graph.segments[i]).length > .001)
    return GateCrossing(points, line.length, overlapping)
