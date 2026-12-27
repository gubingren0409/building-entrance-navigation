"""Verify the Widener exterior route with real map data and controlled library access."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from unittest.mock import patch

import networkx as nx
from shapely.geometry import LineString, Point

from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_notices import Claim, NY
from harvard_official_alignment import features
from harvard_graph import PROJECT
from harvard_surveyed_approach import MORGAN_PATH, WIDENER_APPROACH, WIDENER_DOOR


CLOCK = datetime(2026, 12, 25, 12, tzinfo=NY)
MAIN_DOOR = 8723387673


def checked_plan(live, query, clock):
    class TestClock(datetime):
        @classmethod
        def now(cls, zone):
            return clock.astimezone(zone)

    with patch("harvard_live.datetime", TestClock):
        return live.plan(query)


def set_calendar(live, clock, *, periods, claims=()):
    live.rows = (
        {"id": "D01", "status": "FETCHED", "checked_at": clock, "claims": (),
         "calendar": (clock.date(), {"widener": periods})},
        {"id": "controlled-check", "status": "FETCHED", "checked_at": clock, "claims": claims},
    )


def test(campus):
    live = LiveNavigation(campus_sources=campus)
    surveyed = live.surveyed
    graph = surveyed.graph
    street = next(graph.arcs[i].start for i in graph.by_way[MORGAN_PATH]
                  if graph.arcs[i].start not in {graph.arcs[j].end for j in graph.by_way[MORGAN_PATH]})
    origin = graph.positions[street]
    request = {"x": origin[0], "y": origin[1], "building": "widener",
               "identity": "harvard_id", "step_free": True}
    gate_request = {**request, "building": "morgan_gate", "identity": "visitor"}
    window = [(CLOCK - timedelta(hours=2), CLOCK + timedelta(hours=2))]
    main_text = "Widener Library's main entrance will close on December 25, 2026."
    south_text = "The Massachusetts Avenue entrance of Widener Library will close on December 25, 2026."
    ambiguous_text = "An entrance to Widener Library will close on December 25, 2026."
    whole_text = "The entire Widener Library will close on December 25, 2026."
    def notice(text):
        # Synthetic regression inputs. The URL supplies local authority context.
        return locally_applicable_claims(text,"https://library.harvard.edu/",CLOCK)
    assert notice(main_text)[0].key == "widener:door:main" and notice(main_text)[0].active(CLOCK)
    assert notice(south_text)[0].key == "widener:door:mass_ave" and notice(south_text)[0].active(CLOCK)
    set_calendar(live,CLOCK,periods=window)
    planned = checked_plan(live,request,CLOCK)
    assert planned["status"] == "ROUTE" and planned["door"]["node"] == WIDENER_DOOR
    assert planned["arrival_scope"] == "entrance_approach" and planned["gate_names"] == ["Morgan Gate"]
    assert not planned["permission_verified_at_site"] and 0.7 < planned["door_gap_m"] < 0.8

    polygon = live.nav.graph.polygon(29725638)
    route_line = LineString(planned["route"])
    assert polygon.intersection(route_line).length < .000001
    way_sequence = [graph.arcs[i].way for i in planned["arc_ids"]]
    assert way_sequence == [MORGAN_PATH,MORGAN_PATH,WIDENER_APPROACH]
    target, _ = surveyed.safe_approaches[WIDENER_DOOR]
    oracle = nx.DiGraph()
    for arc in graph.arcs:
        if not arc.restricted and not arc.stairs and arc.id not in surveyed.unaudited_gate:
            oracle.add_edge(arc.start,arc.end,weight=arc.meters)
    independent_m = nx.shortest_path_length(oracle,street,target,weight="weight")
    assert abs(independent_m-planned["distance_m"]) < 1e-7
    assert not nx.has_path(oracle,target,street)
    assert Point(planned["route"][-1]).distance(Point(graph.positions[target])) < 1e-7
    official_path = features(campus,"widener_pathways.json")[MORGAN_PATH]["geometry"]["paths"][0]
    raw_x,raw_y = PROJECT.transform(*official_path[-1])
    unsnapped = checked_plan(live,{**gate_request,"x":raw_x,"y":raw_y},CLOCK)
    assert unsnapped["status"] == "ROUTE" and abs(unsnapped["distance_m"]-16.98756) < .0001

    visitor = checked_plan(live,{**request,"identity":"visitor"},CLOCK)
    assert visitor["status"] != "ROUTE"
    interior_x,interior_y = graph.positions[surveyed.morgan_threshold]
    shared_origin = {**request,"x":interior_x,"y":interior_y,"step_free":False}
    standard = checked_plan(live,shared_origin,CLOCK)
    assert standard["status"] == "ROUTE" and standard["door"]["node"] == MAIN_DOOR
    set_calendar(live,CLOCK,periods=window,claims=notice(main_text))
    alternate = checked_plan(live,{**shared_origin,"preferred_door":MAIN_DOOR},CLOCK)
    assert alternate["status"] == "ROUTE" and alternate["door"]["node"] == WIDENER_DOOR
    assert alternate["network_source"] == "Harvard campus accessible pathways"
    assert not alternate["gate_arc_ids"]
    set_calendar(live,CLOCK,periods=window,claims=notice(south_text))
    alternate_closed = checked_plan(live,{**shared_origin,"preferred_door":WIDENER_DOOR},CLOCK)
    assert alternate_closed["status"] == "ROUTE" and alternate_closed["door"]["node"] == MAIN_DOOR
    short_notice = "Widener Library's Mass. Ave. entrance will close on December 25, 2026."
    assert notice(short_notice)[0].key == "widener:door:mass_ave"
    set_calendar(live,CLOCK,periods=window,claims=notice(short_notice))
    assert checked_plan(live,request,CLOCK)["status"] != "ROUTE"
    set_calendar(live,CLOCK,periods=window,claims=notice(ambiguous_text))
    ambiguous = checked_plan(live,shared_origin,CLOCK)
    assert ambiguous["status"] == "ENTRANCE_SCOPE_UNCERTAIN"
    set_calendar(live,CLOCK,periods=window,claims=notice(whole_text))
    entire_closed = checked_plan(live,shared_origin,CLOCK)
    assert entire_closed["status"] == "BUILDING_CLOSED"
    set_calendar(live,CLOCK,periods=[])
    closed_library = checked_plan(live,request,CLOCK)
    assert closed_library["status"] == "BUILDING_CLOSED"
    gate = checked_plan(live,gate_request,CLOCK)
    assert gate["status"] == "ROUTE" and gate["door"]["node"] == 139
    test_gate_texts = [
        ("Morgan Gate will close on December 25, 2026 from 11 a.m. to 1 p.m. for maintenance.",
         "GATE_CLOSED"),
        ("The accessible sidewalk beside Morgan Gate will close on December 25, 2026.",
         "GATE_ACCESS_UNCERTAIN"),
        ("Morgan Gate will close for maintenance.","GATE_ACCESS_UNCERTAIN"),
        ("Morgan Gate will close to vehicles on December 25, 2026.","ROUTE"),
        ("Morgan Gate will be closed to motor vehicles and pedestrians on December 25, 2026.",
         "GATE_CLOSED"),
        ("Solomon Gate will close on December 25, 2026.","ROUTE"),
    ]
    gate_checks = []
    for source, expected in test_gate_texts:
        clip_claims = notice(source)
        assert len(clip_claims) == 1
        set_calendar(live,CLOCK,periods=window,claims=clip_claims)
        gate_outcome = checked_plan(live,gate_request,CLOCK)
        assert gate_outcome["status"] == expected, (source,gate_outcome["status"])
        if expected != "ROUTE":
            assert checked_plan(live,request,CLOCK)["status"] != "ROUTE"
        gate_checks.append({"controlled_notice":source,"outcome":gate_outcome["status"]})
    assert not any(c.scope == "gate" for c in notice(
        "The information kiosk beside Morgan Gate will close on December 25, 2026."))
    both = notice("Morgan Gate and Solomon Gate will close on December 25, 2026.")
    assert {c.target for c in both} == {"morgan_gate","solomon_gate"}
    set_calendar(live,CLOCK,periods=window,claims=both)
    assert checked_plan(live,gate_request,CLOCK)["status"] == "GATE_CLOSED"
    solomon = features(campus,"functionally_accessible_pathways.json")[36905]["geometry"]["paths"][0]
    sol_x,sol_y = PROJECT.transform(*solomon[0])
    assert checked_plan(live,{**gate_request,"x":sol_x,"y":sol_y,"building":"solomon_gate"},CLOCK
                        )["status"] == "GATE_CLOSED"
    near_closure = CLOCK + timedelta(seconds=55)
    later_notice = notice("Morgan Gate will close on December 25, 2026 from 12:01 p.m. to 1 p.m.")
    set_calendar(live,near_closure,periods=window,claims=later_notice)
    en_route = checked_plan(live,gate_request,near_closure)
    assert en_route["status"] == "RESTRICTION_DURING_WALK"
    set_calendar(live,CLOCK,periods=window,
                 claims=[Claim("yard:yard_entry","LIMIT_ENTRY","yard","yard_entry","foot","announced",
                               CLOCK-timedelta(minutes=1),CLOCK+timedelta(hours=1),"minute",
                               "Controlled competing Yard restriction",None,(),
                               "https://accessibility.harvard.edu/campus-access",CLOCK,None,0,0)])
    disputed = checked_plan(live,gate_request,CLOCK)
    assert disputed["status"] == "GATE_ACCESS_UNCERTAIN"
    set_calendar(live,CLOCK,periods=[(CLOCK-timedelta(hours=1), CLOCK+timedelta(seconds=5))])
    during = checked_plan(live,request,CLOCK)
    assert during["status"] == "ARRIVAL_AFTER_CLOSE"
    live.rows = ()
    near_end = datetime(2027,1,3,23,59,55,tzinfo=NY)
    expiry = checked_plan(live,gate_request,near_end)
    assert expiry["status"] == "RESTRICTION_DURING_WALK"
    return {"experimental_scope":"Real route geometry and reviewed Yard policy; controlled building windows, events and requests",
            "origin_utm_26919":origin,"direction":"street to Yard",
            "native_graph":live.nav.graph.version,"campus_graph":graph.version,
            "path_ways":way_sequence,"networkx_distance_m":independent_m,
            "authorized_exterior_approach":planned,"same_origin_main":standard,"closed_main_alternate":alternate,
            "closed_alternate_main":alternate_closed,"unspecified_door":ambiguous,
            "whole_library_notice":entire_closed,
            "visitor_building":visitor,"closed_library":closed_library,"gate_route":gate,
            "named_gate_controls":gate_checks,"raw_endpoint_gate_route":unsnapped,
            "named_gate_closes_during_walk":en_route,
            "competing_gate_restriction":disputed,"library_closes_during_walk":during,
            "gate_window_expires_during_walk":expiry}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus",type=Path)
    parser.add_argument("receipt",type=Path)
    args = parser.parse_args()
    result = test(args.campus)
    args.receipt.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(result["networkx_distance_m"],result["authorized_exterior_approach"]["door_gap_m"])
