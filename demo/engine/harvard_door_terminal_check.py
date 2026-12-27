"""Compare surveyed thresholds with the two published building representations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from shapely.geometry import LinearRing, LineString, Point, Polygon
from shapely.ops import unary_union

from harvard_graph import CambridgeGraph, PROJECT
from harvard_navigation import BUILDINGS
from harvard_official_alignment import features


DOORS = (
    ("lamont",1735,37432,"entrances.json","functionally_accessible_pathways.json"),
    ("widener",1727,36956,"widener_entrance.json","widener_pathways.json"),
    ("houghton",1736,41200,"entrances.json","functionally_accessible_pathways.json"),
)


def municipal_polygon(feature):
    rings = [LinearRing(coords) for coords in feature["geometry"]["rings"]]
    shells = [Polygon(ring) for ring in rings if not ring.is_ccw]
    holes = [Polygon(ring) for ring in rings if ring.is_ccw]
    return unary_union(shells).difference(unary_union(holes))


def compare(evidence, campus):
    folder = evidence/"door_terminal_evidence"
    source = (folder/"cambridge_buildings.json").read_bytes()
    receipt = json.loads((folder/"cambridge_buildings_receipt.json").read_bytes())
    if sha256(source).hexdigest() != receipt["sha256"]:
        raise ValueError("Cambridge building polygon receipt mismatch")
    city = [(row["attributes"],municipal_polygon(row)) for row in json.loads(source)["features"]]
    native = CambridgeGraph()
    result = []
    for name,door,way,door_layer,walk_layer in DOORS:
        point = features(campus,door_layer)[door]["geometry"]
        terminal = Point(PROJECT.transform(point["x"],point["y"]))
        path = LineString([PROJECT.transform(*xy) for xy in
                           features(campus,walk_layer)[way]["geometry"]["paths"][0]])
        if terminal.distance(path.boundary) > .0001:
            raise ValueError("Campus terminal and path no longer match")
        osm = native.polygon(BUILDINGS[name])
        meta,municipal = max(city,key=lambda item:item[1].intersection(osm).area)
        if not municipal.is_valid or municipal.intersection(osm).area < .7*osm.area:
            raise ValueError("No plausible corresponding municipal building")
        lenses = []
        for source_name,shape in (("OSM",osm),("Cambridge",municipal)):
            lenses.append({
                "source":source_name,"terminal_in_outline":shape.covers(terminal),
                "terminal_boundary_distance_m":shape.boundary.distance(terminal),
                "path_inside_outline_m":shape.intersection(path).length,
                "outline_exterior":list(shape.exterior.coords),
            })
        result.append({
            "building":name,"campus_door":door,"campus_path":way,
            "osm_way":BUILDINGS[name],"cambridge_object_id":meta["OBJECTID"],
            "shape_iou":municipal.intersection(osm).area/municipal.union(osm).area,
            "path_m":path.length,"campus_geometry":list(path.coords),
            "terminal":[terminal.x,terminal.y],"comparison":lenses,
        })
    return {"purpose":"Measure roof or building outline disagreement near documented outdoor door thresholds",
            "coordinate_system":"EPSG:26919","cambridge_source_sha256":receipt["sha256"],
            "osm_graph_sha256":native.version,"field_verified":False,"doors":result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--campus",type=Path)
    args = parser.parse_args()
    result = compare(args.evidence,args.campus or args.evidence/"official_access_extended")
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    for row in result["doors"]:
        print(row["building"],row["cambridge_object_id"],[
            (x["source"],round(x["path_inside_outline_m"],3)) for x in row["comparison"]])
