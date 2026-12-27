"""Recalculate junction geometry and the assembled walking paths independently."""
import argparse
from datetime import timedelta
from hashlib import sha256
import json
import math
from pathlib import Path

import networkx as nx
from shapely.geometry import LinearRing, LineString, Point, Polygon
from shapely.ops import unary_union

from harvard_graph import PROJECT
from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_street_join import MUNICIPAL_SHA256
from harvard_widener_check import CLOCK, checked_plan, set_calendar


CASES = (("morgan_gate",7924465565,97.8945612544), ("solomon_gate",7631495432,63.5332446784))


def raw_surfaces(folder):
    data = (folder/"city_sidewalk_surfaces.json").read_bytes()
    receipt = json.loads((folder/"city_surfaces_receipt.json").read_bytes())
    assert sha256(data).hexdigest() == receipt["sha256"]
    response = json.loads(data)
    assert response["spatialReference"]["wkid"] == 26919
    return {r["attributes"]["OBJECTID"]:r for r in response["features"]}


def sidewalk_polygon(feature):
    assert feature["attributes"]["GRADE"] == "At-Grade"
    shells, holes = [], []
    for coords in feature["geometry"]["rings"]:
        ring = LinearRing(coords)
        (holes if ring.is_ccw else shells).append(Polygon(ring))
    return unary_union(shells).difference(unary_union(holes))


def geometric_reviews(evidence, live):
    folder = evidence/"street_junctions"
    surfaces = raw_surfaces(folder)
    raw_centerlines = (evidence/"TRANS_SidewalkCenterlines.geojson").read_bytes()
    assert sha256(raw_centerlines).hexdigest() == MUNICIPAL_SHA256
    centerlines = json.loads(raw_centerlines)["features"]
    surveyed = live.surveyed
    native = live.nav.graph
    rows = {}
    for name, j in surveyed.street_junctions.items():
        a = Point(native.positions[j.review.native_junction])
        b = Point(surveyed.graph.positions[j.campus_node])
        seam = LineString([a,b])
        assert sidewalk_polygon(surfaces[j.review.city_surface]).covers(seam)
        assert not any(obj.intersects(seam) for obj in (*native.obstacles,*native.boundaries))
        assert math.isclose(seam.length,j.alignment_m,abs_tol=1e-7)
        centerline, footpath = [centerlines[i] for i in j.review.city_features]
        assert centerline["properties"]["TYPE"] == "SIDEWALK"
        assert footpath["properties"]["TYPE"] == "PFOOTPATH-CL"
        street = LineString([PROJECT.transform(*v) for v in centerline["geometry"]["coordinates"]])
        branch = [Point(PROJECT.transform(*v)) for v in footpath["geometry"]["coordinates"]]
        assert min(street.distance(e) for e in (branch[0],branch[-1])) < .001
        rows[name] = {"seam":list(seam.coords),"alignment_m":seam.length,
                      "city_sidewalk":j.review.city_surface,
                      "city_type":surfaces[j.review.city_surface]["attributes"]["TYPE"],
                      "dist_to_city_centerline_m":[street.distance(a),street.distance(b)],
                      "city_branch_pair":j.review.city_features,"obstacle_intersection":False}
    assert len(rows) == 2
    return rows


def oracle_distance(live, query_node, gate, route):
    native, surveyed = live.nav.graph, live.surveyed
    j = surveyed.street_junctions[gate]
    graph = nx.DiGraph()
    for source, original in (("native",native),("campus",surveyed.graph)):
        omitted = surveyed.solomon_exit if source == "campus" else ()
        for arc in original.arcs:
            if not arc.restricted and not arc.stairs and arc.id not in omitted:
                graph.add_edge((source,arc.start),(source,arc.end),weight=arc.meters,edge=arc.id)
    graph.add_edge(("native",j.review.native_junction),("campus",j.campus_node),weight=j.alignment_m)
    target = surveyed.morgan_threshold if gate == "Morgan Gate" else surveyed.yard_threshold
    actual = nx.shortest_path_length(graph,("native",query_node),("campus",target),weight="weight")
    assert math.isclose(actual,route["distance_m"],abs_tol=1e-7)
    assert not nx.has_path(graph,("campus",target),("campus",j.campus_node))
    return actual


def exercise(evidence, campus=None):
    live = LiveNavigation(campus_sources=campus or evidence/"official_access_extended")
    reviews = geometric_reviews(evidence,live)
    hours = [(CLOCK-timedelta(hours=1),CLOCK+timedelta(hours=2))]
    set_calendar(live,CLOCK,periods=hours)
    runs = []
    for destination, node, expected in CASES:
        native_xy = live.nav.graph.positions[node]
        query = {"x":native_xy[0],"y":native_xy[1],"building":destination,"identity":"visitor","step_free":True}
        result = checked_plan(live,query,CLOCK)
        assert result["status"] == "ROUTE" and result["native_arc_ids"]
        assert math.isclose(result["distance_m"],expected,abs_tol=1e-6)
        label = "Morgan Gate" if destination == "morgan_gate" else "Solomon Gate"
        assert result["street_junction"]["gate"] == label and result["gate_legs"][0]["gate"] == label
        truth = oracle_distance(live,node,label,result)
        native_blocked = frozenset({result["native_arc_ids"][0]})
        target = live.surveyed.morgan_threshold if destination == "morgan_gate" else live.surveyed.yard_threshold
        controlled = live.surveyed.walk_from_map(*native_xy,target,native_blocked,None,feeder=label,
                                                allow_solomon=label=="Solomon Gate",
                                                allow_morgan=label=="Morgan Gate")
        assert controlled is None or not set(controlled.native_arc_ids)&native_blocked
        straight_distance = sum(math.dist(a,b) for a,b in zip(result["route"],result["route"][1:]))
        assert math.isclose(straight_distance,result["distance_m"],abs_tol=1e-6)
        runs.append({"query":query,"origin_osm_node":node,"route":result,"oracle_m":truth,
                     "controlled_closed_prefix_edge":next(iter(native_blocked)),
                     "controlled_alternative_m":controlled.meters if controlled else None})

    q = {**runs[0]["query"],"building":"widener","identity":"harvard_id"}
    baseline = checked_plan(live,q,CLOCK)
    assert baseline["status"]=="ROUTE" and baseline["door"]["node"]==1727
    visitor = checked_plan(live,{**q,"identity":"visitor"},CLOCK)
    assert visitor["status"] != "ROUTE"
    text = "Morgan Gate will close on December 25, 2026 from 12:02 p.m. to 1 p.m."
    notice = locally_applicable_claims(text,"https://accessibility.harvard.edu/campus-access",CLOCK)
    assert len(notice)==1 and notice[0].start.hour==12 and notice[0].start.minute==2
    before = CLOCK+timedelta(seconds=35)
    set_calendar(live,before,periods=hours,claims=notice)
    arrived_after_gate_closed = checked_plan(live,q,before)
    assert arrived_after_gate_closed["status"]=="ROUTE"
    assert arrived_after_gate_closed["arrival_estimate_local"] > notice[0].start.isoformat()
    during = CLOCK+timedelta(seconds=42)
    set_calendar(live,during,periods=hours,claims=notice)
    gate_closed_on_arrival = checked_plan(live,q,during)
    assert gate_closed_on_arrival["status"]=="RESTRICTION_DURING_WALK"
    return {"geometry":reviews,"street_origins":runs,"widener_controlled_open":baseline,
            "visitor_library_denied":visitor["status"],"timed_gate_test":{
                "input":text,"departure_before":before.isoformat(),"departure_during":during.isoformat(),
                "reaches_gate_before_closure":arrived_after_gate_closed,
                "would_cross_after_closure":gate_closed_on_arrival}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--campus",type=Path,help="Restore the reviewed Harvard geometry elsewhere")
    args = parser.parse_args()
    result = exercise(args.evidence,args.campus)
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    for item in result["street_origins"]:
        print(item["query"]["building"],item["oracle_m"],item["controlled_alternative_m"])
