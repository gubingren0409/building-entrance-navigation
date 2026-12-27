"""Build the fixed eastern corridor from the previously screened map candidate."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from shapely.geometry import LineString, Point, shape
from shapely.ops import transform, unary_union

from harvard_east_river import CROSSINGS, START, assemble
from harvard_eliot_corridor_probe import load_snapshot
from harvard_graph import PROJECT
from harvard_jfk_extension import boundary_way, context_type
from harvard_memorial_coverage_trial import current_navigation, motor_crossing_audit, mark_matches


def clean_tags(tags):
    return {key: value for key, value in tags.items()
            if key not in {"source", "source_ref", "note", "fixme", "description"}}


def build(evidence, output):
    previous = evidence / "stage54_memorial_crossings"
    measurement = json.loads((previous / "measured_connector.json").read_bytes())
    options = measurement["with_city_marking_gate"]["rows"]
    longest, = (row for row in options if row["origin"] == START)
    trace = longest["least_total_approach_nodes"]
    street_ways = longest["least_total_approach_ways"]
    for option in options:
        offset = trace.index(option["origin"])
        if trace[offset:] != option["least_total_approach_nodes"]:
            raise ValueError("The reviewed alternatives do not converge onto one public corridor")

    digest, nodes, ways, positions = load_snapshot(evidence / "jfk_connector/osm_latest.xml")
    if digest != measurement["osm_sha256"]:
        raise ValueError("Unexpected OSM edition")
    city = previous / "city_east_markings_internal.geojson"
    marking_sha, matches = mark_matches(city, sorted(CROSSINGS), ways, positions)
    if marking_sha != measurement["east_markings_sha256"]:
        raise ValueError("Unexpected edition of Cambridge markings")
    motor_conflicts = motor_crossing_audit(longest, ways, positions, CROSSINGS)
    if not motor_conflicts or any(not row["covered_by_marked_path"] for row in motor_conflicts):
        raise ValueError("A motor-road intersection lacks an identified marked crossing")

    walking = current_navigation(evidence)
    base = walking.nav.graph
    line = LineString([positions[n] for n in trace])
    if walking.surveyed.yard_area.intersects(line):
        raise ValueError("Exterior river approach enters the Yard")
    near = line.buffer(50)
    protection = line.buffer(8)
    obstacles, context = [], []
    for key, way in ways.items():
        points = [positions[n] for n in way["nodes"]]
        if len(points) < 2:
            continue
        extent = LineString(points)
        if boundary_way(way) and extent.intersects(protection):
            obstacles.append(key)
        if (kind := context_type(way)) and extent.intersects(near):
            context.append([key, kind, points, way["tags"].get("name", ""), None])

    def shaped_way(key):
        way = ways[key]
        return {"id": key, "type": "way", "nodes": way["nodes"], "tags": clean_tags(way["tags"])}

    unique = sorted(set(street_ways))
    included_nodes = sorted({node for key in unique + obstacles for node in ways[key]["nodes"]})
    payload = {"base_graph": base.version, "osm_sha256": digest, "city_markings_sha256": marking_sha,
               "route": trace, "ways_along_route": street_ways,
               "ways": [shaped_way(key) for key in unique], "obstacles": [shaped_way(key) for key in obstacles],
               "nodes": [{"id": key, "type": "node", "lat": nodes[key]["lat"], "lon": nodes[key]["lon"],
                          "tags": clean_tags(nodes[key]["tags"])} for key in included_nodes],
               "city_crosswalk_markings": {str(key): item["city_marking_ids_within_one_meter"]
                                           for key, item in matches.items()},
               "map_context": context}
    extended = assemble(base, payload)
    output.mkdir(exist_ok=True, parents=True)
    patch = output / "reviewed_east_river.json"
    patch.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8")
    centerlines = output / "city_sidewalk_centerlines.geojson"
    full_centerlines = json.loads(centerlines.read_bytes())["features"]
    municipal = unary_union([transform(PROJECT.transform, shape(f["geometry"])) for f in full_centerlines
                             if f["properties"]["TYPE"] in {"SIDEWALK", "PFOOTPATH-CL", "CWALK-CL"}])
    if municipal.is_empty:
        raise ValueError("No City sidewalk or crosswalk geometry was available")
    road_receipt = json.loads((output / "permit_route_scope.json").read_bytes())
    closest = []
    observed_kinds = sorted(set(f["properties"]["TYPE"] for f in full_centerlines))
    for n, node in enumerate(trace):
        closest.append((n, municipal.distance(Point(positions[node]))))
    summary = {"patch_sha256": sha256(patch.read_bytes()).hexdigest(), "base_graph": base.version,
               "preview_graph": extended.version, "underlying_osm_sha256": digest,
               "original_arcs": len(base.arcs), "new_arcs": len(extended.east_river_arcs),
               "ordinary_approach_m": line.length, "links_within_city_centerline_buffer_m": {
                   str(radius): line.intersection(municipal.buffer(radius)).length for radius in (1, 3, 6)},
               "city_centerline_sha256": sha256(centerlines.read_bytes()).hexdigest(),
               "city_centerline_layer_types": observed_kinds, "largest_nearest_centerline_gaps": sorted(
                   closest, key=lambda row: -row[1])[:8],
               "road_centerline_intersections": motor_conflicts, "crosswalk_matches": matches,
               "city_permit_receipt": {"checked_at": road_receipt["checked_at"],
                                       "nearest_approach_permit": road_receipt["candidates"][0]},
               "field_status": "UNKNOWN", "step_free_status": "UNKNOWN"}
    (output / "build_receipt.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf8")
    print(json.dumps({key: summary[key] for key in ("patch_sha256", "new_arcs", "ordinary_approach_m",
                                                  "links_within_city_centerline_buffer_m")}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("evidence", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    build(args.evidence, args.output)
