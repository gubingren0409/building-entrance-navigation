"""Directed routing on the existing Cambridge OSM graph.

Coordinates are UTM zone 19N. Each edge retains its original OSM way and
direction. Temporary closures overlay the graph and never mutate it.
"""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from heapq import heappop, heappush
from pathlib import Path
import json
import math

from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree


DEMO = Path(__file__).resolve().parents[1]
PROJECT = Transformer.from_crs(4326, 26919, always_xy=True)
INVERSE = Transformer.from_crs(26919, 4326, always_xy=True)
EPS = 1e-7
MAX_CLICK_GAP_M = 1.6
DENIED = frozenset({"private", "no", "customers", "delivery", "emergency"})


@dataclass(frozen=True)
class Arc:
    id: int
    start: int
    end: int
    way: int
    meters: float
    stairs: bool
    restricted: bool
    step_free_unverified: bool = False


@dataclass(frozen=True)
class Start:
    point: tuple
    node: int | None
    seeds: tuple
    gap_m: float


@dataclass(frozen=True)
class PathResult:
    door: int
    meters: float
    edges: tuple
    expanded: int


class CambridgeGraph:
    def __init__(self, osm_path=None, graph_path=None, *, components=None):
        if components is None:
            osm_path = Path(osm_path or DEMO / "engine/data/U_osm.json")
            graph_path = Path(graph_path or DEMO / "lamont/graph.json")
            osm_bytes, graph_bytes = osm_path.read_bytes(), graph_path.read_bytes()
            osm, arc_records = json.loads(osm_bytes), json.loads(graph_bytes)
        else:
            osm, arc_records = components
            osm_bytes, graph_bytes = (json.dumps(item, sort_keys=True).encode() for item in components)
        self.version = sha256(osm_bytes + graph_bytes).hexdigest()
        self.bounds = osm["bounds"]
        self.nodes = {row["id"]: row for row in osm["elements"] if row["type"] == "node"}
        self.ways = {row["id"]: row for row in osm["elements"] if row["type"] == "way"}
        self.positions = {
            key: PROJECT.transform(row["lon"], row["lat"]) for key, row in self.nodes.items()
        }
        self.arcs = []
        self.outgoing = defaultdict(list)
        self.by_way = defaultdict(set)
        self.segments = []
        self.physical = defaultdict(list)
        self.obstacles = []
        self.boundaries = []
        for way in self.ways.values():
            tags = way.get("tags", {})
            ids = way["nodes"]
            coords = [self.positions[n] for n in ids]
            if len(coords) < 2:
                continue
            if tags.get("barrier") in {"fence", "wall", "retaining_wall", "hedge"}:
                self.boundaries.append(LineString(coords))
            restricted_area = tags.get("access") in DENIED and not tags.get("highway")
            if (tags.get("building") or restricted_area) and len(coords) >= 4 and ids[0] == ids[-1]:
                shape = Polygon(coords)
                if shape.is_valid:
                    self.obstacles.append(shape)
        obstacle_index = STRtree(self.obstacles)
        boundary_index = STRtree(self.boundaries)
        for u, v, data in arc_records:
            way = self.ways[data["way"]]
            tags = way.get("tags", {})
            length = data["weight"]
            if length <= EPS or not math.isclose(length, math.dist(self.positions[u], self.positions[v]), abs_tol=EPS):
                raise ValueError("Invalid or non-geometric native arc weight")
            segment = LineString([self.positions[u], self.positions[v]])
            barriers = [self.boundaries[i] for i in boundary_index.query(segment)]
            walls = [self.obstacles[i] for i in obstacle_index.query(segment)]
            access = tags.get("foot", tags.get("access"))
            node_tags = [self.nodes[n].get("tags", {}) for n in (u, v)]
            restricted = (
                access in DENIED
                or any(t.get("foot", t.get("access")) in DENIED for t in node_tags)
                or any(segment.relate_pattern(wall, "T********") for wall in walls)
                or any(segment.crosses(barrier) or segment.overlaps(barrier) for barrier in barriers)
            )
            stairs = tags.get("highway") == "steps" or tags.get("wheelchair") == "no"
            arc = Arc(len(self.arcs), u, v, way["id"], length, stairs, restricted,
                      data.get("step_free_unverified", False))
            self.arcs.append(arc)
            self.segments.append(segment)
            self.outgoing[u].append(arc.id)
            self.by_way[arc.way].add(arc.id)
            self.physical[min(u, v), max(u, v)].append(arc.id)
        self.vertices = {n for arc in self.arcs for n in (arc.start, arc.end)}
        self.index = STRtree(self.segments)
        self.obstacle_index = obstacle_index
        self.boundary_index = boundary_index

    def polygon(self, way):
        return Polygon([self.positions[n] for n in self.ways[way]["nodes"]])

    def intersecting_arcs(self, area):
        """Only edge interiors entering the polygon interior are selected."""
        return frozenset(
            int(i) for i in self.index.query(area)
            if self.segments[i].relate_pattern(area, "T********")
        )

    def bind(self, x, y, *, endpoint_tolerance=EPS):
        """Project the click onto its nearest physical segment, before filtering.

        A tap is the user's estimate. The route begins at the returned point on
        the path. No connector from the raw tap is displayed or assumed.
        """
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Coordinates must be finite")
        p = Point(x, y)
        idx = int(self.index.nearest(p))
        segment = self.segments[idx]
        q = segment.interpolate(segment.project(p))
        gap = p.distance(q)
        if gap > MAX_CLICK_GAP_M:
            return None
        if gap > EPS:
            correction = LineString([p, q])
            if any(correction.relate_pattern(self.obstacles[i], "T********")
                   for i in self.obstacle_index.query(correction)):
                return None
            if any(correction.intersects(self.boundaries[i])
                   for i in self.boundary_index.query(correction)):
                return None
        point = q.x, q.y
        arc = self.arcs[idx]
        pair = min(arc.start, arc.end), max(arc.start, arc.end)
        for node in pair:
            if math.dist(point, self.positions[node]) < endpoint_tolerance:
                node_gap = math.dist((x,y),self.positions[node])
                if node_gap <= MAX_CLICK_GAP_M:
                    return Start(self.positions[node], node, (), node_gap)
        peers = self.index.query(p.buffer(gap + EPS))
        for i in peers:
            edge = self.arcs[i]
            other_pair = min(edge.start, edge.end), max(edge.start, edge.end)
            if other_pair != pair and p.distance(self.segments[i]) <= gap + EPS:
                return None
        seeds = []
        for edge_id in self.physical[pair]:
            edge = self.arcs[edge_id]
            distance = math.dist(point, self.positions[edge.end])
            seeds.append((edge.end, distance, edge_id))
        return Start(point, None, tuple(seeds), gap)

    def can_use(self, edge_id, closed, step_free):
        edge = self.arcs[edge_id]
        return (edge_id not in closed and not edge.restricted
                and not (step_free and (edge.stairs or edge.step_free_unverified)))

    def search(self, start, goals, closed, step_free=False, astar=False, penalties=None,
               stats=None, potential=None):
        goals = set(goals) & self.vertices
        if not goals:
            return None
        penalties = penalties or {}

        def estimate(node):
            if potential is not None:
                return potential.get(node, math.inf)
            if not astar:
                return 0.0
            p = self.positions[node]
            return min(math.dist(p, self.positions[end]) for end in goals)

        queue = []
        distances = {}
        previous = {}
        seeds = ((start.node, 0.0, None),) if start.node is not None else start.seeds
        for node, meters, edge_id in seeds:
            if edge_id is not None and not self.can_use(edge_id, closed, step_free):
                continue
            if edge_id is not None and edge_id in penalties:
                meters *= 1 + penalties[edge_id] / self.arcs[edge_id].meters
            if meters < distances.get(node, math.inf):
                distances[node] = meters
                previous[node] = None, edge_id
                heappush(queue, (meters + estimate(node), meters, node))

        expanded = 0
        while queue:
            _, cost, u = heappop(queue)
            if cost != distances[u]:
                continue
            expanded += 1
            if stats is not None:
                stats[0] += 1
            if u in goals:
                edges = []
                cursor = u
                while cursor is not None:
                    cursor, edge_id = previous[cursor]
                    if edge_id is not None:
                        edges.append(edge_id)
                return PathResult(u, cost, tuple(reversed(edges)), expanded)
            for edge_id in self.outgoing[u]:
                if not self.can_use(edge_id, closed, step_free):
                    continue
                arc = self.arcs[edge_id]
                meters = cost + arc.meters + penalties.get(edge_id, 0.0)
                if meters < distances.get(arc.end, math.inf):
                    distances[arc.end] = meters
                    previous[arc.end] = u, edge_id
                    heappush(queue, (meters + estimate(arc.end), meters, arc.end))
        return None

    def geometry(self, start, path):
        return [start.point, *(self.positions[self.arcs[i].end] for i in path.edges)]
