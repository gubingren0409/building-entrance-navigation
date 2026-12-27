"""Audited street-side joins between documented Harvard and OSM junctions."""
from collections import defaultdict
from dataclasses import dataclass
import math

from shapely.geometry import LineString

from harvard_graph import PROJECT, PathResult, Start


NATIVE_VERSION = "0c64ebf6e8d35a8008e480ff8431aeef539c24fd25bd03f707e52db4e74f6854"
MUNICIPAL_SHA256 = "a501424349344dd1db5e103b3ed79918aff5077d9f028b3220a353c1b1dfae5a"


@dataclass(frozen=True)
class JunctionReview:
    name: str
    campus_way: int
    outside_index: int
    campus_file: str
    campus_sha256: str
    native_junction: int
    native_gate: int
    native_gate_way: int
    native_sidewalk_ways: tuple
    city_features: tuple
    city_surface: int


REVIEWS = (
    JunctionReview("Solomon Gate",36905,0,"functionally_accessible_pathways.json",
                   "4bd013a7fc20fb27b6b9eaeac0c34da3784f602d0e5a385b48b47ba6ff3d6059",
                   345507513,631509365,54678866,(817122403,),(3544,4151),7684),
    JunctionReview("Morgan Gate",36957,-1,"widener_pathways.json",
                   "1d9c54cdb938c81a6ad7ab3e297dc4a3a0caf4d5388e01d2385c45af0cb5b950",
                   4503189159,11016356110,1330780769,(817122401,817122402),(3814,4216),9051),
)


@dataclass(frozen=True)
class StreetJunction:
    review: JunctionReview
    campus_node: int
    alignment_m: float

    def public_record(self):
        return {"gate": self.review.name, "osm_sidewalk_node": self.review.native_junction,
                "campus_path": self.review.campus_way, "alignment_m": self.alignment_m,
                "municipal_feature_indexes": self.review.city_features,
                "city_sidewalk_surface_id":self.review.city_surface}


@dataclass(frozen=True)
class CampusWalk:
    start: Start
    campus_path: PathResult
    route: list
    native_arc_ids: tuple = ()
    prefix_m: float = 0
    junction: StreetJunction | None = None
    native_expanded: int = 0
    native_reuse: str | None = None

    @property
    def meters(self):
        return self.prefix_m + self.campus_path.meters

    def api_fields(self):
        result = {"start": self.start.point, "click_gap_m": self.start.gap_m,
                  "route": self.route, "distance_m": self.meters, "arc_ids": self.campus_path.edges,
                  "network_source": "Harvard campus accessible pathways"}
        if self.junction:
            result.update(network_source="OpenStreetMap sidewalks and Harvard campus accessible pathways",
                          native_arc_ids=self.native_arc_ids, street_junction=self.junction.public_record(),
                          sidewalk_and_alignment_m=self.prefix_m,native_search_expanded=self.native_expanded)
            if self.native_reuse:
                result["native_reuse"] = self.native_reuse
        return result


def reviewed_junctions(native, campus, campus_rows, vertex_by_coordinate, receipt):
    """Enable only the two reviewed editions and recheck local geometry and access."""
    if getattr(native, "reviewed_native_version", native.version) != NATIVE_VERSION:
        return {}
    digests = {entry["file"]: entry["sha256"] for entry in receipt["records"]}
    result = {}
    for item in REVIEWS:
        if digests.get(item.campus_file) != item.campus_sha256:
            continue
        path = campus_rows[item.campus_way]["geometry"]["paths"][0]
        approach = tuple(round(v,10) for v in path[item.outside_index])
        campus_node = vertex_by_coordinate[approach]
        native_node = item.native_junction
        if campus_node not in campus.vertices or native_node not in native.vertices:
            continue
        native_way = native.ways[item.native_gate_way]["nodes"]
        neighbours = {frozenset((a,b)) for a,b in zip(native_way,native_way[1:])}
        if (frozenset((native_node,item.native_gate)) not in neighbours
                or native.nodes[item.native_gate].get("tags",{}).get("barrier") != "gate"):
            continue
        if not all(any(native.arcs[i].way == way and native.can_use(i,frozenset(),True)
                       for i in native.outgoing[native_node])
                   for way in item.native_sidewalk_ways):
            continue
        left, right = native.positions[native_node], PROJECT.transform(*approach)
        offset = math.dist(left,right)
        line = LineString([left,right])
        if (offset > 1 or any(line.intersects(native.obstacles[i]) for i in native.obstacle_index.query(line))
                or any(line.intersects(native.boundaries[i]) for i in native.boundary_index.query(line))):
            continue
        result[item.name] = StreetJunction(item,campus_node,offset)
    return result


def native_feeder_ancestors(native, junctions, closed=frozenset()):
    """A static directed superset of the starts that can reach each sidewalk join."""
    if not junctions:
        return {}
    predecessors = defaultdict(list)
    for arc in native.arcs:
        if native.can_use(arc.id,closed,True):
            predecessors[arc.end].append(arc.start)
    result = {}
    for junction in junctions.values():
        destination = junction.review.native_junction
        seen = {destination}
        frontier = [destination]
        while frontier:
            for predecessor in predecessors[frontier.pop()]:
                if predecessor not in seen:
                    seen.add(predecessor)
                    frontier.append(predecessor)
        result[destination] = frozenset(seen)
    return result
