"""Compare address and path-based exposure plus the reviewed permanent crossing."""
import argparse
import json
from math import dist
from pathlib import Path

from shapely.geometry import LineString, Point

from harvard_eliot_house import WALKWAY
from harvard_jfk_detour_trial import brief
from harvard_live import LiveNavigation
from harvard_notice_state import instant
from harvard_sidewalk_permits import permit_rows


def run(args):
    body = (args.evidence / "city_dunster_permit.json").read_bytes()
    receipt = json.loads((args.evidence / "city_dunster_permit_receipt.json").read_bytes())
    clock = instant(receipt["checked_at"])
    permits, refused = permit_rows(body, clock.date())
    assert len(permits) == 1 and refused == 0 and permits[0]["walkway_scope"] == WALKWAY
    permit = permits[0]
    settings = dict(campus_sources=args.campus, crosswalk_network=args.crosswalks, jfk_network=args.jfk,
                    yard_connector=args.yard, jfk_detour=args.detour)
    earlier = LiveNavigation(**settings)
    reviewed = LiveNavigation(**settings, jfk_eliot_crossing=args.evidence / "reviewed_jfk_memorial_crossing.json")
    graph = reviewed.nav.graph
    mask = set(reviewed.walkway_choices[WALKWAY]["native_arc_ids"])
    added = set(graph.by_way[816847848])
    assert len(mask) == 24 and len(added) == 4 and not mask.intersection(added)
    assert graph.arcs[:len(earlier.nav.graph.arcs)] == earlier.nav.graph.arcs
    assert all(graph.arcs[i].step_free_unverified for i in added)
    assert reviewed.snapshot(clock)[0].closed_arcs.isdisjoint(mask)

    def request(xy, step_free=False):
        return {"x": xy[0], "y": xy[1], "building": "yard_entry", "identity": "visitor", "step_free": step_free}

    east = graph.positions[7629147475]
    west = graph.positions[7628615194]
    signal = graph.positions[11728621869]
    on_crosswalk = tuple(a + .21*(b-a) for a, b in zip(east, signal, strict=True))
    middle = graph.segments[min(mask)].interpolate(.5, normalized=True)
    choices = {"east_landing": request(east), "west_landing": request(west),
               "close_to_east_on_crossing": request(on_crosswalk), "inside_sidewalk": request((middle.x, middle.y)),
               "memorial_corner_no_alternative": request(graph.positions[7628877404]),
               "north_of_permit": request(graph.positions[7629147515]), "step_free_east_landing": request(east, True)}
    comparisons = {}
    for label, normal in choices.items():
        with_avoidance = {**normal, "avoid_walkway": WALKWAY}
        comparisons[label] = {"query": normal, "earlier_normal": brief(earlier.plan(normal, now=clock)),
                              "earlier_avoidance": brief(earlier.plan(with_avoidance, now=clock)),
                              "reviewed_normal": brief(reviewed.plan(normal, now=clock)),
                              "reviewed_avoidance": brief(reviewed.plan(with_avoidance, now=clock))}
        avoided = comparisons[label]["reviewed_avoidance"]
        if avoided["status"] == "ROUTE":
            assert not mask.intersection(avoided["native_arc_ids"])
            if normal["step_free"]:
                assert not added.intersection(avoided["native_arc_ids"])

    same_landing = comparisons["east_landing"]
    assert same_landing["earlier_avoidance"]["status"] != "ROUTE"
    assert same_landing["reviewed_avoidance"]["status"] == "ROUTE"
    assert added.intersection(same_landing["reviewed_avoidance"]["native_arc_ids"])
    assert all(comparisons[k]["reviewed_avoidance"]["status"] != "ROUTE"
               for k in ("inside_sidewalk", "memorial_corner_no_alternative", "step_free_east_landing"))
    assert comparisons["west_landing"]["reviewed_normal"]["route"] == comparisons["west_landing"]["reviewed_avoidance"]["route"]

    probes = []
    address = Point(permit["xy"])
    for node in sorted(graph.vertices):
        xy = graph.positions[node]
        if dist(xy, permit["xy"]) > 225:
            continue
        normal = reviewed.plan(request(xy), now=clock)
        if normal["status"] != "ROUTE" or len(normal["route"]) < 2:
            continue
        gap = LineString(normal["route"]).distance(address)
        probes.append({"origin_node": node, "distance_to_address_m": gap, "address_alert": gap <= 12,
                       "edge_scope_alert": bool(mask.intersection(normal["native_arc_ids"])),
                       "distance_m": normal["distance_m"], "original_walkway_arcs": sorted(mask.intersection(normal["native_arc_ids"]))})
    scope_counts = {label: sum(probe["address_alert"] == address and probe["edge_scope_alert"] == scope for probe in probes)
                    for label, address, scope in (("both", True, True), ("address_only", True, False),
                                                  ("edge_only", False, True), ("neither", False, False))}
    return {"observed_clock": clock.isoformat(), "probe_radius_m": 225, "permit": permit,
            "scope_truth_basis": "Intersection with the reviewed permit candidate's mapped arcs; field access not observed",
            "scope_counts": scope_counts, "probes": probes, "comparisons": comparisons,
            "graph_edges_before": len(earlier.nav.graph.arcs), "graph_edges_after": len(graph.arcs),
            "candidate_sidewalk_arcs": sorted(mask), "permanent_crossing_arcs": sorted(added),
            "candidate_sidewalk_m": sum(graph.arcs[i].meters for i in mask)/2,
            "added_crossing_m": sum(graph.arcs[i].meters for i in added)/2, "field_closure_observed": False}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "detour", "evidence", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    result = run(args)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(result["scope_counts"])
    for name, paired in result["comparisons"].items():
        print(name, [(key, r["status"], r["distance_m"]) for key, r in paired.items() if key != "query"])
