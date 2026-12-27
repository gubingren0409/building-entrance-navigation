"""Charge an explicitly reviewed public-surface connection to the HKS walkway."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import dist, isclose
from pathlib import Path

from harvard_graph import PROJECT


JFK_HUB = 7628615186
MUNICIPAL_RECEIPT = "3f6884dfb7b5f62e970200e42fb495c8754ed5fa23305a8d63fdbb26f084646a"
JFK_OSM = "e19e12197349bd7af432a4067a7eda683be5e7b883595dd0f52bd7abd98d9e0a"


@dataclass(frozen=True)
class JoinedWalk:
    points: list
    street_edges: tuple
    street_m: float
    link_m: float
    campus_m: float
    local_start_index: int

    @property
    def meters(self):
        return self.street_m + self.link_m + self.campus_m


class HKSJoin:
    def __init__(self, certificate, graph, approach):
        raw = Path(certificate).read_bytes()
        if sha256(raw).hexdigest() != MUNICIPAL_RECEIPT:
            raise ValueError("The HKS street connection requires the reviewed municipal evidence")
        evidence = json.loads(raw)
        self.endpoints = tuple(PROJECT.transform(*point) for point in evidence["coordinates_wgs84"])
        if (getattr(graph, "jfk_source", {}).get("sha256") != JFK_OSM or JFK_HUB not in graph.vertices
                or self.endpoints != (graph.positions[JFK_HUB], approach.points[0])
                or not evidence["surface_is_contiguous"] or not evidence["complete_0_5_m_envelope_inside_sidewalk"]
                or any(layer["count"] for layer in evidence["city_paved_layer_intersections_with_0_5_m_envelope"])):
            raise ValueError("The reviewed HKS link no longer connects the two checked sidewalks")
        self.link_m = dist(*self.endpoints)
        if not isclose(self.link_m, evidence["charged_connector_m"], abs_tol=0.000001):
            raise ValueError("The mapped connection length changed")
        self.graph = graph
        self.approach = approach
        self.outside_reviewed_street = frozenset(range(len(graph.arcs))) - graph.jfk_arcs

    def route(self, x, y, closed):
        start = self.graph.bind(x, y)
        if start is None:
            return None
        street = self.graph.search(start, {JFK_HUB}, closed | self.outside_reviewed_street, astar=True)
        if street is None:
            return None
        points = self.graph.geometry(start, street)
        if points[-1] != self.endpoints[0]:
            raise ValueError("The street route missed the checked HKS connector endpoint")
        # The first campus point makes the charged surface segment explicit in the displayed route.
        return JoinedWalk([*points, *self.approach.points], tuple(street.edges), street.meters,
                          self.link_m, self.approach.line.length, len(points) - 1)
