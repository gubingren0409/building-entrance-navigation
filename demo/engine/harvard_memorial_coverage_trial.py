"""Compare the mapped Memorial connection with and without one unverified segment."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from math import dist
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
import networkx as nx
from shapely.geometry import LineString, box, shape
from shapely.strtree import STRtree
from shapely.ops import transform

from harvard_eliot_corridor_probe import MOTOR_ROADS, load_snapshot, network, search
from harvard_eliot_house import WALKWAY
from harvard_graph import PROJECT
from harvard_live import LiveNavigation
from harvard_memorial_coverage import JFK_MAP, RIVER_PATH, WAY
from harvard_notices import NY


EAST_RIVER_STARTS = (8766414568, 7841481421, 7629147477)
SEAM = 1000520857
PERMANENT_SIGNALS = (1263862544, 817464473)
LOCAL_APPROACH = (WAY, *PERMANENT_SIGNALS, 1384747933, 1384747934)
EAST_CROSSINGS = (354210195, 816847843, 816847824, 816847827)
WORK_SCOPE_EXAMPLES = (947048958, 816816414, 816847849, 843886549)
UNCHECKED_PAIR = (7631678821, 64065270)


def backdrop(axis, extent, ways, locations):
    roads, buildings = [], []
    for way in ways.values():
        coords = [locations[n] for n in way["nodes"]]
        if len(coords) <= 1 or not LineString(coords).intersects(extent):
            continue
        tags = way["tags"]
        if "building" in tags and coords[0] == coords[-1]:
            buildings.append(coords)
        elif tags.get("highway") in {"primary", "secondary", "tertiary", "residential", "service"}:
            roads.append(coords)
    axis.add_collection(PolyCollection(buildings, facecolor="#dfd9cb", edgecolor="#c5bcad", linewidth=.7))
    axis.add_collection(LineCollection(roads, colors="#dfded6", linewidths=4))
    west, south, east, north = extent.bounds
    axis.set(xlim=(west, east), ylim=(south, north), aspect="equal", xticks=[], yticks=[])
    axis.set_facecolor("#f8f5ec")
    for spine in axis.spines.values():
        spine.set_visible(False)


def plot(output, result, ways, locations):
    fig, axis = plt.subplots(figsize=(9.1, 5.1), layout="constrained")
    west, east = locations[64065270][0] - 32, locations[8766414568][0] + 25
    south, north = locations[8766414568][1] - 24, locations[SEAM][1] + 34
    backdrop(axis, box(west, south, east, north), ways, locations)
    candidate = result["pairs"][0]["one_segment_assumed_open"]
    other_ways = set(e["way"] for e in candidate["edges"]).difference(PERMANENT_SIGNALS, WORK_SCOPE_EXAMPLES[:1])
    for label, color, style, allowed in (
        ("Mapped approach", "#567981", "solid", other_ways),
        ("Permanent marked crossing", "#174953", "solid", PERMANENT_SIGNALS),
        ("Connector, opening unverified", "#bb6328", "dashed", (WORK_SCOPE_EXAMPLES[0],)),
    ):
        pieces = [(edge["from"], edge["to"]) for edge in candidate["edges"] if edge["way"] in allowed]
        axis.add_collection(LineCollection([[locations[a], locations[b]] for a, b in pieces],
                                           colors=color, linewidths=3.3, linestyles=style, label=label))
    origin = locations[EAST_RIVER_STARTS[0]]
    seam = locations[SEAM]
    a, b = (locations[node] for node in UNCHECKED_PAIR)
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    for mark, label, offset, color in (
        (origin, "River-side start", (-6, -18), "#567981"),
        (seam, "First node in the\nnavigation graph", (8, 8), "#174953"),
        (middle, "4.87 m with no verified\ncurrent opening", (-119, -35), "#a14e20"),
    ):
        axis.scatter(*mark, color=color, edgecolor="white", s=46, zorder=4)
        axis.annotate(label, mark, xytext=offset, textcoords="offset points", fontsize=9, color=color,
                      arrowprops={"arrowstyle": "-", "color": color, "linewidth": .65})
    axis.set(title="Memorial Drive river-side approach to Harvard")
    axis.legend(loc="upper right", frameon=False, fontsize=8)
    axis.text(.015, .018, "Topology experiment. Verify access on site. © OpenStreetMap contributors · ODbL",
              transform=axis.transAxes, color="#536060", fontsize=7)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"memorial_river_connection.{suffix}", dpi=260)
    plt.close(fig)


def plot_east(output, result, ways, locations):
    fig, axis = plt.subplots(figsize=(9, 5.6), layout="constrained")
    trial = result["candidate_runtime_joins"]["rows"][0]
    screened = result["with_city_marking_gate"]["rows"][0]
    candidate = LineString([locations[n] for n in screened["least_total_approach_nodes"]])
    nearby = LineString([locations[e["from"]] for e in result["east_detours"][0]["first_runtime_join"]["edges"]]
                        + [locations[trial["nearest_seam"]]])
    west, south, east, north = candidate.union(nearby).bounds
    backdrop(axis, box(west - 122, south - 48, east + 72, north + 53), ways, locations)
    axis.plot(*nearby.xy, color="#687686", linestyle="--", linewidth=2, label="Nearest contact · planner refuses")
    axis.plot(*candidate.xy, color="#196e63", linewidth=3, label="Marking-screened approach · Yard route from contact")
    for coord, label, offset, color in (
        (locations[trial["origin"]], "River-side start", (-46, 10), "#365750"),
        (locations[trial["nearest_seam"]], f"{trial['nearest_seam_approach_m']:.1f} m · dead end", (9, -4), "#4e5d6c"),
        (locations[screened["least_total_seam"]],
         f"{screened['least_total_approach_m']:.1f} m · campus contact", (9, 9), "#196e63"),
    ):
        axis.scatter(*coord, s=42, color=color, edgecolors="white", zorder=5)
        axis.annotate(label, coord, xytext=offset, textcoords="offset points", color=color, fontsize=9,
                      arrowprops={"arrowstyle": "-", "color": color, "linewidth": .65})
    axis.set(title="Eastward alternatives to the Harvard walking network")
    axis.legend(loc="upper left", frameon=False, fontsize=8)
    axis.text(.015, .018, "Offline map candidates · No field verification · © OpenStreetMap contributors · ODbL",
              transform=axis.transAxes, color="#536060", fontsize=7)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"memorial_east_candidates.{suffix}", dpi=260)
    plt.close(fig)


def mark_matches(marking_file, crossings, ways, locations, *, required=True):
    body = marking_file.read_bytes()
    markings = [(f["properties"]["OBJECTID"], transform(PROJECT.transform, shape(f["geometry"])))
                for f in json.loads(body)["features"]]
    matches = {}
    for key in crossings:
        crossing = LineString([locations[n] for n in ways[key]["nodes"]])
        matched = sorted(identifier for identifier, g in markings if g.distance(crossing) <= 1)
        if required and len(matched) < 3:
            raise ValueError(f"Insufficient City marking correspondence for way {key}")
        matches[key] = {"meters": crossing.length, "city_marking_ids_within_one_meter": matched}
    return sha256(body).hexdigest(), matches


def current_navigation(evidence, *, east_river=None, quincy_approach=None, campus=None, hks_campus=None,
                       hks_join=None, notice_state_path=None):
    sources = campus if campus is not None else evidence / "official_access_extended"
    yard = (sources / "verified_walking_connector_internal.json" if campus is not None
            else evidence / "yard_connection_independent/verified_walking_connector_internal.json")
    return LiveNavigation(
        crosswalk_network=evidence / "crosswalk_evidence/brattle_reviewed_osm.json",
        campus_sources=sources,
        jfk_network=evidence / "jfk_connector/reviewed_jfk_final.json",
        yard_connector=yard,
        jfk_detour=evidence / "jfk_permit_detour/reviewed_detour_links.json",
        jfk_eliot_crossing=evidence / "eliot_house_scope/reviewed_jfk_memorial_crossing.json",
        east_river=east_river,
        quincy_approach=quincy_approach,
        hks_campus=hks_campus,
        hks_join=hks_join,
        notice_state_path=notice_state_path,
    )


def runnable_joins(walking, locations, outgoing, shared):
    clock = datetime(2026, 12, 26, 12, tzinfo=NY)
    start, end = clock - timedelta(hours=1), clock + timedelta(hours=2)
    policy = replace(walking.yard_policy, start=start, end=end, public_from=start.date(),
                     public_through=end.date(), observed=start.date())
    walking.yard_review.load = lambda: policy
    trial = nx.DiGraph()
    for node, edges in outgoing.items():
        if node in shared:
            continue
        for target, way, meters, _ in edges:
            edge = LineString([locations[node], locations[target]])
            if walking.surveyed.yard_area.intersects(edge):
                continue
            trial.add_edge(node, target, weight=meters, way=way)
    runtime_scores = {}
    for node in sorted(shared.intersection(trial)):
        x, y = locations[node]
        route = walking.plan({"x": x, "y": y, "building": "yard_entry", "identity": "visitor",
                              "avoid_walkway": WALKWAY}, now=clock)
        result = {"status": route["status"]}
        if route["status"] == "ROUTE" and dist(route["route"][0], (x, y)) <= .03:
            result.update(meters=route["distance_m"], gate=route.get("gate_names"), arcs=route.get("native_arc_ids"))
        runtime_scores[node] = result
    rows = []
    for origin in EAST_RIVER_STARTS:
        costs, paths = nx.single_source_dijkstra(trial, origin)
        reachable = costs.keys() & runtime_scores.keys()
        ordinary = min(reachable, key=lambda node: (costs[node], node), default=None)
        accepted = {node for node in reachable if "meters" in runtime_scores[node]}
        best = min(accepted, key=lambda node: (costs[node] + runtime_scores[node]["meters"], node), default=None)
        row = {"origin": origin, "runtime_contacts": len(reachable), "runtime_routable_to_yard": len(accepted),
               "nearest_seam": ordinary, "nearest_seam_approach_m": costs.get(ordinary),
               "nearest_seam_result": runtime_scores.get(ordinary), "least_total_seam": best}
        if best is not None:
            row.update(least_total_approach_m=costs[best], least_total_inside_result=runtime_scores[best],
                       least_total_m=costs[best] + runtime_scores[best]["meters"],
                       least_total_approach_nodes=paths[best],
                       least_total_approach_ways=[trial[u][v]["way"] for u, v in zip(paths[best], paths[best][1:])])
        rows.append(row)
    return {"controlled_policy": "Visitor Yard access window with JFK permit avoidance selected",
            "clock": clock.isoformat(), "rows": rows}


def motor_crossing_audit(row, ways, locations, supported):
    motor_kinds = MOTOR_ROADS | {"trunk", "trunk_link", "motorway", "motorway_link",
                                 "tertiary_link", "road", "track"}
    surface = [(k, way) for k, way in ways.items() if way["tags"].get("highway") in motor_kinds
               and way["tags"].get("layer", "0") == "0"
               and not any(way["tags"].get(tag, "no") != "no" for tag in ("bridge", "tunnel"))]
    tree = STRtree([LineString([locations[n] for n in way["nodes"]]) for _, way in surface])
    nodes = row.get("least_total_approach_nodes", [])
    road_ways = row.get("least_total_approach_ways", [])
    if not road_ways:
        return []
    crossing_lines = [LineString([locations[a], locations[b]])
                      for a, b, k in zip(nodes, nodes[1:], road_ways) if k in supported]
    crossing_tree = STRtree(crossing_lines)
    report = {}
    for a, b, k in zip(nodes, nodes[1:], road_ways):
        segment = LineString([locations[a], locations[b]])
        for idx in tree.query(segment, predicate="intersects"):
            road, way = surface[idx]
            touch = segment.intersection(tree.geometries[idx])
            if touch.is_empty:
                continue
            key = (road, tuple(round(value, 1) for value in touch.centroid.coords[0]))
            found = bool(len(crossing_tree.query(touch.buffer(.15), predicate="intersects")))
            entry = report.setdefault(key, {"street": way["tags"].get("name"), "road_way": road,
                                             "xy_m": key[1], "covered_by_marked_path": False, "walk_ways": []})
            entry["covered_by_marked_path"] |= found
            if k not in entry["walk_ways"]:
                entry["walk_ways"].append(k)
    return list(report.values())


def compare(snapshot, marking_file, east_markings, evidence, output):
    digest, nodes, ways, locations = load_snapshot(snapshot)
    if digest != JFK_MAP or tuple((nodes[n]["lon"], nodes[n]["lat"]) for n in ways[WAY]["nodes"]) != RIVER_PATH:
        raise ValueError("Map differs from the edition used to review this walk")
    marking_sha, crossing_matches = mark_matches(marking_file, PERMANENT_SIGNALS, ways, locations)
    east_sha, east_matches = mark_matches(east_markings, EAST_CROSSINGS, ways, locations)
    broad = network(ways, nodes, locations, strict=True, avoid_named_river=False,
                    excluded=frozenset(WORK_SCOPE_EXAMPLES))
    strict = {node: [edge for edge in edges if edge[1] in LOCAL_APPROACH] for node, edges in broad.items()}
    a, b = UNCHECKED_PAIR
    if tuple(ways[WORK_SCOPE_EXAMPLES[0]]["nodes"][:2]) != (a, b):
        raise ValueError("The held-out connection no longer has the reviewed ordered nodes")
    meters = dist(locations[a], locations[b])
    relaxed = strict.copy()
    relaxed[a] = [*strict[a], (b, WORK_SCOPE_EXAMPLES[0], meters, "current_opening_unverified")]
    relaxed[b] = [*strict[b], (a, WORK_SCOPE_EXAMPLES[0], meters, "current_opening_unverified")]
    pairs = []
    for source in EAST_RIVER_STARTS:
        held = search(source, {SEAM}, strict)
        controlled = search(source, {SEAM}, relaxed)
        assert held["end"] is None and controlled["end"] == SEAM
        assert [e["way"] for e in controlled["edges"] if e["unverified"]] == [WORK_SCOPE_EXAMPLES[0]]
        pairs.append({"unverified_segment_excluded": held, "one_segment_assumed_open": controlled})
    walking = current_navigation(evidence)
    runtime = walking.nav.graph
    shared = {node for node in runtime.vertices.intersection(locations)
              if dist(runtime.positions[node], locations[node]) < .03}
    east_detours = []
    for start in EAST_RIVER_STARTS:
        first_join = search(start, shared, broad)
        assert first_join["end"] is not None
        east_detours.append({"first_runtime_join": first_join,
                             "same_west_runtime_node": search(start, {SEAM}, broad),
                             "edge_count_outside_runtime": sum(not runtime.by_way.get(edge["way"])
                                                               for edge in first_join["edges"])})
    candidate_joins = runnable_joins(walking, locations, broad, shared)
    crossing_ways = {k for k, way in ways.items() if way["tags"].get("footway") == "crossing"
                     or "crossing" in way["tags"] or way["tags"].get("cycleway") == "crossing"}
    road_crossings = {edge[1] for edges in broad.values() for edge in edges} & crossing_ways
    _, available_marks = mark_matches(east_markings, sorted(road_crossings), ways, locations, required=False)
    supported = {k for k, row in available_marks.items() if len(row["city_marking_ids_within_one_meter"]) >= 3}
    filtered = {node: [edge for edge in edges if edge[1] not in crossing_ways or edge[1] in supported]
                for node, edges in broad.items()}
    qualified_joins = runnable_joins(walking, locations, filtered, shared)
    used = {k for row in candidate_joins["rows"] if row["least_total_seam"] is not None
            for k in row["least_total_approach_ways"]}
    result = {"osm_sha256": digest, "city_markings_sha256": marking_sha, "east_markings_sha256": east_sha,
              "scope": "Local west approach tested separately from the wider frozen JFK pedestrian network",
              "working_scope_exclusions": WORK_SCOPE_EXAMPLES, "static_signal_matches": crossing_matches,
              "east_crossing_matches": east_matches, "east_detours": east_detours,
              "candidate_runtime_joins": candidate_joins, "with_city_marking_gate": qualified_joins,
              "selected_approach_crossing_checks": {k: available_marks[k] for k in sorted(used & road_crossings)},
              "city_marking_gate_motor_intersections": motor_crossing_audit(qualified_joins["rows"][0],
                                                                            ways, locations, supported),
              "unverified_segment": {"from": a, "to": b, "way": WORK_SCOPE_EXAMPLES[0], "meters": meters},
              "pairs": pairs, "field_state": "UNKNOWN", "deployed_route_changes": 0}
    output.mkdir(parents=True, exist_ok=True)
    (output / "measured_connector.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    plot(output, result, ways, locations)
    plot_east(output, result, ways, locations)
    print(json.dumps({"gap_m": meters, "conditional_costs_m": [p["one_segment_assumed_open"]["meters"]
                                                                for p in pairs]}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("snapshot", "city_markings", "east_markings", "evidence", "output"):
        cli.add_argument(arg, type=Path)
    options = cli.parse_args()
    compare(options.snapshot, options.city_markings, options.east_markings, options.evidence, options.output)
