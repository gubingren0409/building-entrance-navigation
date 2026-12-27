"""Internal Harvard campus-map approach graph verified at exact survey vertices."""
from functools import lru_cache
from hashlib import sha256
from threading import Lock
import json
import math

from shapely.geometry import LineString, Point

from harvard_graph import CambridgeGraph, INVERSE, MAX_CLICK_GAP_M, PROJECT, Start
from harvard_navigation import LAMONT_AUTOMATIC, LAMONT_STANDARD
from harvard_official_alignment import features
from harvard_replanning import Overlay, Query, Replanner
from harvard_street_join import CampusWalk, native_feeder_ancestors, reviewed_junctions
from harvard_yard_connector import YARD_WALKING_WAY, add_reviewed_connector, load_yard_area


CAMPUS_SOURCES = {"entrances.json", "functionally_accessible_pathways.json", "quincy_yard_gates.json"}
WIDENER_SOURCES = {"widener_entrance.json", "widener_pathways.json", "widener_gate.json"}
MORGAN_PATH = 36957
LAMONT_APPROACH = 37432
LAMONT_DOOR = LAMONT_AUTOMATIC
LAMONT_OUTDOOR_WALK = 37209
WIDENER_APPROACH = 36956
WIDENER_DOOR = 1727
SURVEY_ROUNDING_M = .0001


def morgan_wall_crossing(segment, native, gate_xy):
    wall = LineString([native.positions[n] for n in native.ways[940438792]["nodes"]])
    native_gate = Point(native.positions[11016356110])
    crossing = segment.intersection(wall)
    return (crossing.geom_type == "Point" and not crossing.is_empty
            and native.nodes[11016356110]["tags"].get("name") == "Morgan Gate"
            and native_gate.distance(Point(gate_xy)) < 3
            and segment.distance(Point(gate_xy)) < .15
            and crossing.distance(native_gate) < .2)


def exterior_stop(segment, official_door, building):
    """Stop on the mapped approach immediately outside the conflicting footprint."""
    threshold = segment.intersection(building.boundary)
    distance = segment.intersection(building).length
    start, end = [Point(p) for p in segment.coords]
    if (threshold.geom_type != "Point" or threshold.is_empty or distance <= 0 or distance > 1
            or not building.covers(official_door)):
        return None
    if start.distance(official_door) < .001 and not building.covers(end):
        return 0, segment.interpolate(segment.project(threshold) + .01)
    if end.distance(official_door) < .001 and not building.covers(start):
        return 1, segment.interpolate(segment.project(threshold) - .01)
    return None


class SurveyedApproach:
    """Route on surveyed paths, with street feeders only at reviewed junctions."""
    def __init__(self, folder, native, yard_connector=None, *, moving_origin=False,
                 reuse_campus_suffix=True, static_feeder_potential=True):
        self.native = native
        self.moving_origin = moving_origin
        self.native_planners = {}
        self.native_planners_lock = Lock()
        receipt = json.loads((folder / "manifest.json").read_bytes())
        names = {row["file"] for row in receipt["records"]}
        with_widener = bool(names & WIDENER_SOURCES)
        expected = CAMPUS_SOURCES | (WIDENER_SOURCES if with_widener else set())
        if len(receipt["records"]) != len(expected) or names != expected:
            raise ValueError("Unexpected campus source receipt inventory")
        for row in receipt["records"]:
            filename = row["file"]
            if sha256((folder / filename).read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("Campus source digest changed")
        entries = features(folder,"entrances.json")
        link_rows = features(folder,"functionally_accessible_pathways.json")
        morgan_point = None
        if with_widener:
            entries.update(features(folder,"widener_entrance.json"))
            link_rows.update(features(folder,"widener_pathways.json"))
            official = features(folder,"widener_gate.json")[139]["geometry"]
            morgan_point = PROJECT.transform(official["x"],official["y"])
        coords = {}
        ways = []
        arcs = []
        self.door_nodes = {}
        self.safe_approaches = {}

        def index(ll):
            ll = tuple(round(v, 10) for v in ll[:2])
            return coords.setdefault(ll, len(coords) + 1)

        for oid, row in entries.items():
            point = row["geometry"]
            self.door_nodes[oid] = index([point["x"],point["y"]])
        lamont_point = entries[LAMONT_DOOR]["geometry"]
        clipped_approaches = {LAMONT_APPROACH: (LAMONT_DOOR, native.polygon(29634503),
                                               Point(PROJECT.transform(lamont_point["x"], lamont_point["y"])))}
        morgan_inside = None
        if with_widener:
            door_feature = entries[WIDENER_DOOR]["geometry"]
            widener_door = Point(PROJECT.transform(door_feature["x"],door_feature["y"]))
            if Point(native.positions[389964664]).distance(widener_door) <= 1.5:
                clipped_approaches[WIDENER_APPROACH] = WIDENER_DOOR, native.polygon(29725638), widener_door
            # The gate way is digitized from the interior junction towards the street.
            first = link_rows[MORGAN_PATH]["geometry"]["paths"][0][0]
            if first != link_rows[WIDENER_APPROACH]["geometry"]["paths"][0][-1]:
                raise ValueError("Morgan crossing does not meet the verified interior junction")
            morgan_inside = index(first)
        for oid, row in link_rows.items():
            attrs = row["attributes"]
            if str(attrs.get("travel_direction")) not in {"1","2","3"}:
                continue
            if attrs.get("access_wheelchair") != 1 or attrs.get("accessible") != "Yes":
                continue
            for path in row["geometry"]["paths"]:
                ids = list(map(index, path))
                points = [PROJECT.transform(*(round(value,10) for value in p[:2])) for p in path]
                ways.append({"type":"way","id":oid,"nodes":ids,"tags":{"highway":"footway"}})
                for i,(u,v) in enumerate(zip(ids,ids[1:])):
                    if u == v:
                        continue
                    a,b = points[i],points[i+1]
                    segment = LineString([a,b])
                    conflicts = [native.obstacles[j] for j in native.obstacle_index.query(segment)
                                 if native.obstacles[j].buffer(-.08).intersection(segment).length > .03]
                    barriers = [native.boundaries[j] for j in native.boundary_index.query(segment)
                                if segment.crosses(native.boundaries[j]) or segment.overlaps(native.boundaries[j])]
                    obstructed = bool(barriers)
                    if oid == MORGAN_PATH and obstructed and morgan_point:
                        obstructed = (len(barriers) != 1
                                      or not morgan_wall_crossing(segment,native,morgan_point))
                    if oid in clipped_approaches and len(conflicts) == 1 and not obstructed:
                        door, building, official = clipped_approaches[oid]
                        if conflicts[0].equals(building) and (clip := exterior_stop(segment, official, building)):
                            side, exterior = clip
                            if i + side in {0, len(ids) - 1}:
                                ll = tuple(round(v, 10) for v in INVERSE.transform(exterior.x, exterior.y))
                                xy = PROJECT.transform(*ll)
                                kept = LineString([xy, points[i + 1 - side]])
                                if kept.length > .01 and not kept.intersects(building):
                                    key = index(ll)
                                    ids[i+side], points[i+side] = key, xy
                                    u,v = ids[i],ids[i+1]
                                    a,b = points[i],points[i+1]
                                    self.safe_approaches[door] = key, official.distance(Point(xy))
                                    conflicts = []
                    if conflicts or obstructed:
                        continue
                    dist = math.dist(a,b)
                    if oid != MORGAN_PATH and str(attrs["travel_direction"]) in {"1","2"}:
                        arcs.append([u,v,{"way":oid,"weight":dist}])
                    if str(attrs["travel_direction"]) in {"1","3"}:
                        arcs.append([v,u,{"way":oid,"weight":dist}])
        nodes = [{"type":"node","id":n,"lat":lat,"lon":lon} for (lon,lat),n in coords.items()]
        gate_points = link_rows[36905]["geometry"]["paths"]
        self.yard_area = None
        self.native_inside_only = self.native_outside_only = frozenset()
        if yard_connector is not None:
            if morgan_inside is None or len(gate_points) != 1:
                raise ValueError("The Yard walking link requires both reviewed survey anchors")
            solomon_inside = coords[tuple(round(v, 10) for v in gate_points[0][-1][:2])]
            self.yard_area = load_yard_area()
            add_reviewed_connector(yard_connector, native, self.yard_area, nodes, ways, arcs,
                                   morgan_inside, solomon_inside)
            self.native_outside_only = native.intersecting_arcs(self.yard_area)
            self.native_inside_only = frozenset(i for i, segment in enumerate(native.segments)
                                               if not self.yard_area.covers(segment))
        self.graph = CambridgeGraph(components=({"bounds":native.bounds,"elements":nodes+ways}, arcs))
        standard = entries.get(LAMONT_STANDARD)
        if (standard and standard["attributes"].get("use_type") == "Standard Door"
                and standard["attributes"].get("facility_id") == entries[LAMONT_DOOR]["attributes"].get("facility_id")):
            shared = link_rows[LAMONT_OUTDOOR_WALK]["geometry"]["paths"][0][-1]
            if shared == link_rows[LAMONT_APPROACH]["geometry"]["paths"][0][0]:
                node = coords[tuple(round(value, 10) for value in shared[:2])]
                endpoint = Point(self.graph.positions[node])
                gap = endpoint.distance(Point(self.graph.positions[self.door_nodes[LAMONT_STANDARD]]))
                if (node in self.graph.vertices and 0.98 < gap < 1.00
                        and not native.polygon(29634503).covers(endpoint)):
                    # Keep the surveyed shared endpoint. No connector enters the building footprint.
                    self.safe_approaches[LAMONT_STANDARD] = node, gap
        self.street_junctions = reviewed_junctions(native,self.graph,link_rows,coords,receipt)
        self.feeder_ancestors = native_feeder_ancestors(native, self.street_junctions, self.native_outside_only)
        self.cached_campus_path = lru_cache(maxsize=64)(self.campus_path) if reuse_campus_suffix else None
        self.native_feeder_potentials = {}
        if static_feeder_potential and not moving_origin:
            bounds = Replanner(native, reverse_potential=True)
            for junction in self.street_junctions.values():
                goal = junction.review.native_junction
                self.native_feeder_potentials[goal] = bounds.lower_bounds({goal})
        self.yard_connector_arcs = frozenset(self.graph.by_way.get(YARD_WALKING_WAY, ()))
        self.unaudited_gate = frozenset(self.graph.by_way[36905])
        self.morgan_gate = frozenset(self.graph.by_way[MORGAN_PATH])
        self.gate_arcs = self.unaudited_gate | self.morgan_gate
        self.morgan_threshold = morgan_inside if self.morgan_gate else None
        self.morgan_location = morgan_point
        gate_feature = features(folder,"quincy_yard_gates.json")[134]["geometry"]
        gate_position = PROJECT.transform(gate_feature["x"],gate_feature["y"])
        gate_line = LineString([PROJECT.transform(*p[:2]) for p in gate_points[0]])
        self.solomon_exit = frozenset(i for i in self.unaudited_gate
            if gate_line.project(Point(self.graph.segments[i].coords[0])) >
               gate_line.project(Point(self.graph.segments[i].coords[-1])))
        self.yard_threshold = None
        if len(gate_points)==1 and gate_line.distance(Point(gate_position))<0.1:
            inward = tuple(round(v,10) for v in gate_points[0][-1][:2])
            self.yard_threshold = coords[inward]
        self.gate_location = gate_position
        lamont = self.door_nodes[LAMONT_DOOR]
        if lamont not in self.graph.vertices and LAMONT_DOOR not in self.safe_approaches:
            approach_nodes = {node for edge in self.graph.by_way[LAMONT_APPROACH]
                              for node in (self.graph.arcs[edge].start, self.graph.arcs[edge].end)}
            if approach_nodes:
                target = min(approach_nodes, key=lambda node: math.dist(
                    self.graph.positions[node], self.graph.positions[lamont]))
                gap = math.dist(self.graph.positions[target], self.graph.positions[lamont])
                if gap <= MAX_CLICK_GAP_M:
                    self.safe_approaches[LAMONT_DOOR] = target, gap

    def native_restrictions(self, point):
        if self.yard_area is not None and self.yard_area.covers(Point(point)):
            return self.native_inside_only
        return self.native_outside_only

    def crosses_yard_boundary(self, raw, snapped):
        if self.yard_area is None or tuple(raw) == tuple(snapped):
            return False
        return LineString([raw, snapped]).intersects(self.yard_area.boundary)

    def bind_local(self, x, y):
        start = self.graph.bind(x,y,endpoint_tolerance=SURVEY_ROUNDING_M)
        if start is not None and self.crosses_yard_boundary((x, y), start.point):
            return None
        if start is None or start.gap_m <= SURVEY_ROUNDING_M:
            return start
        correction = LineString([(x,y),start.point])
        if (any(correction.relate_pattern(self.native.obstacles[i],"T********")
                for i in self.native.obstacle_index.query(correction))
                or any(correction.intersects(self.native.boundaries[i])
                       for i in self.native.boundary_index.query(correction))):
            return None
        return start

    def door_target(self, door_id, allow_approach):
        target = self.door_nodes.get(door_id)
        if target not in self.graph.vertices and allow_approach and door_id in self.safe_approaches:
            target, _ = self.safe_approaches[door_id]
        return target

    def closed_gates(self, allow_solomon, allow_morgan):
        closed = self.solomon_exit if allow_solomon and self.yard_threshold else self.unaudited_gate
        return closed if allow_morgan else closed | self.morgan_gate

    def campus_path(self, start, target, closed, theatre, *, step_free=True):
        if target not in self.graph.vertices:
            return None
        if theatre is not None:
            if theatre.covers(Point(start.point)):
                return None
            closed |= self.graph.intersecting_arcs(theatre)
        return self.graph.search(start,{target},closed,step_free=step_free,astar=True)

    def plan(self, x, y, door_id, theatre=None, allow_approach=False, *,
             allow_solomon=False, allow_morgan=False):
        target = self.door_target(door_id,allow_approach)
        start = self.bind_local(x,y)
        if start is None:
            return None
        path = self.campus_path(start,target,self.closed_gates(allow_solomon,allow_morgan),theatre)
        return (start, path) if path is not None else None

    def plan_yard_threshold(self, x, y, theatre=None, *, via_morgan=False):
        """Only called with active reviewed public entry at the selected gate."""
        start = self.bind_local(x,y)
        target = self.morgan_threshold if via_morgan else self.yard_threshold
        if start is None:
            return None
        path = self.campus_path(start,target,self.closed_gates(not via_morgan,via_morgan),theatre)
        return (start,path) if path is not None else None

    def walk_from_map(self, x, y, target, native_closed, theatre, *,
                      feeder, allow_solomon=False, allow_morgan=False, native_astar=False, preflight=True,
                      native_step_free=True, campus_step_free=True, origin=None):
        closed = self.closed_gates(allow_solomon,allow_morgan)
        direct = self.bind_local(x,y) if origin is None else origin.campus()
        if direct is not None:
            path = self.campus_path(direct,target,closed,theatre,step_free=campus_step_free)
            if path is not None:
                return CampusWalk(direct,path,self.graph.geometry(direct,path))
            if self.yard_area is None or self.yard_area.covers(Point(direct.point)):
                return None
        junction = self.street_junctions.get(feeder)
        if junction is None or not (allow_morgan if feeder == "Morgan Gate" else allow_solomon):
            return None
        start = self.native.bind(x,y) if origin is None else origin.street()
        if (start is None or self.crosses_yard_boundary((x, y), start.point)
                or self.yard_area is not None and self.yard_area.covers(Point(start.point))):
            return None
        native_closed |= self.native_outside_only
        if preflight and native_step_free:
            reachable = self.feeder_ancestors[junction.review.native_junction]
            if start.node is not None:
                if start.node not in reachable:
                    return None
            elif not any(node in reachable and self.native.can_use(edge,native_closed,True)
                         for node,_,edge in start.seeds):
                return None
        local = Start(self.graph.positions[junction.campus_node],junction.campus_node,(),0)
        local_search = self.cached_campus_path if self.cached_campus_path is not None and theatre is None else self.campus_path
        campus_path = local_search(local,target,closed,theatre,step_free=campus_step_free)
        if campus_path is None:
            return None
        if theatre is not None:
            transfer = LineString([self.native.positions[junction.review.native_junction],local.point])
            if theatre.covers(Point(start.point)) or theatre.intersects(transfer):
                return None
            native_closed |= self.native.intersecting_arcs(theatre)
        goal = junction.review.native_junction
        reuse = None
        if self.moving_origin:
            context = goal, native_step_free, native_astar
            with self.native_planners_lock:
                planner = self.native_planners.get(context)
                if planner is None:
                    planner = Replanner(self.native, astar=native_astar, joint=True, reuse=True, moving_suffix=True)
                    self.native_planners[context] = planner
                prefix, _ = planner.route(Query(start, frozenset({goal}), step_free=native_step_free),
                                          Overlay(frozenset(native_closed)))
                reuse = planner.reuse_kind
        else:
            prefix = self.native.search(start,{goal},native_closed,step_free=native_step_free,astar=native_astar,
                                        potential=self.native_feeder_potentials.get(goal))
        if prefix is None:
            return None
        route = self.native.geometry(start,prefix) + self.graph.geometry(local,campus_path)
        return CampusWalk(start,campus_path,route,prefix.edges,prefix.meters+junction.alignment_m,
                          junction,0 if reuse else prefix.expanded,reuse)

    def entry_legs(self, walk):
        remaining = walk.meters
        windows = {}
        for arc_id in reversed(walk.campus_path.edges):
            lower = max(walk.prefix_m,remaining-self.graph.arcs[arc_id].meters)
            if arc_id in self.gate_arcs:
                gate = "Morgan Gate" if arc_id in self.morgan_gate else "Solomon Gate"
                after = windows[gate][1] if gate in windows else remaining
                windows[gate] = lower,after
            remaining = lower
        return [{"gate":gate,"begin_m":bounds[0],"end_m":bounds[1]}
                for gate,bounds in windows.items()]
