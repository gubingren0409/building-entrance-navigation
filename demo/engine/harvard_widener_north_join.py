"""Reviewed map registration from inside the Yard to Widener's north approach."""
from dataclasses import dataclass

from shapely.geometry import LineString

from harvard_graph import Start
from harvard_navigation import WIDENER_MAIN
from harvard_street_join import NATIVE_VERSION
from harvard_yard_connector import YARD_WALKING_WAY


MORGAN_INTERIOR_OSM_WAY = 1331083464
MORGAN_OSM_PAIR = frozenset({389964663, 389962296})
MAX_JOIN_M = .15


@dataclass(frozen=True)
class WidenerNorthJoin:
    campus_node: int
    native_start: Start

    def public_record(self):
        return {"registration_near": "Morgan Gate", "osm_way": MORGAN_INTERIOR_OSM_WAY,
                "map_alignment_m": self.native_start.gap_m}


def reviewed_morgan_interior(surveyed):
    native = surveyed.native
    if (getattr(native, "reviewed_native_version", None) != NATIVE_VERSION
            or not surveyed.yard_connector_arcs or not surveyed.morgan_threshold
            or "Morgan Gate" not in surveyed.street_junctions or WIDENER_MAIN not in native.vertices):
        return None
    campus_node = surveyed.morgan_threshold
    point = surveyed.graph.positions[campus_node]
    start = native.bind(*point)
    if start is None or start.node is not None or len(start.seeds) != 2 or start.gap_m > MAX_JOIN_M:
        return None
    sides = [native.arcs[edge] for _, _, edge in start.seeds]
    if any(arc.way != MORGAN_INTERIOR_OSM_WAY or {arc.start, arc.end} != MORGAN_OSM_PAIR or arc.restricted
           for arc in sides):
        return None
    seam = LineString([point, start.point])
    if not surveyed.yard_area.contains(seam) or any(
        bank[i].intersects(seam) for bank, index in (
            (native.obstacles, native.obstacle_index), (native.boundaries, native.boundary_index)
        ) for i in index.query(seam)
    ):
        return None
    inside = native.segments[sides[0].id]
    campus_walk = [surveyed.graph.segments[i] for i in surveyed.graph.by_way[YARD_WALKING_WAY]
                   if surveyed.graph.arcs[i].start == campus_node]
    if len(campus_walk) != 1 or campus_walk[0].intersection(inside.buffer(.25)).length < 2:
        return None
    return WidenerNorthJoin(campus_node, start)
