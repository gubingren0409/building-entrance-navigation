"""Audit official campus pathways against existing OSM without adding snap links."""
import argparse
import json
import math
from pathlib import Path

import networkx as nx
from shapely.geometry import LineString, Point

from harvard_graph import CambridgeGraph, PROJECT


def features(folder, filename):
    obj = json.loads((folder / filename).read_bytes())
    assert obj["spatialReference"].get("wkid") == 4326
    return {f["attributes"]["objectid"]: f for f in obj["features"]}


def campus_geometries(folder):
    entries = features(folder, "entrances.json")
    records = features(folder, "functionally_accessible_pathways.json")
    gates = features(folder, "quincy_yard_gates.json")
    door_positions = {
        key: PROJECT.transform(record["geometry"]["x"], record["geometry"]["y"])
        for key, record in entries.items()
    }
    paths = {
        key: [[PROJECT.transform(*point[:2]) for point in path] for path in record["geometry"]["paths"]]
        for key, record in records.items()
    }
    gate = gates[134]["geometry"]
    return door_positions, paths, PROJECT.transform(gate["x"], gate["y"])


def route_reachability(paths, start, target, *, bidirectional):
    net = nx.DiGraph()
    for key, lines in paths.items():
        for points in lines:
            rounded = [tuple(round(value, 4) for value in point) for point in points]
            for a, b in zip(rounded, rounded[1:]):
                net.add_edge(a, b, way=key, distance=math.dist(a, b))
                if bidirectional:
                    net.add_edge(b, a, way=key, distance=math.dist(a,b))
    s, t = (tuple(round(value, 4) for value in p) for p in (start, target))
    try:
        coords = nx.shortest_path(net, s, t, weight="distance")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    records = [net[a][b] for a,b in zip(coords,coords[1:])]
    return {"distance_m": sum(row["distance"] for row in records),
            "campus_path_ids": list(dict.fromkeys(row["way"] for row in records)),
            "coordinates_utm19n": coords}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("official_access", type=Path)
    p.add_argument("json", type=Path)
    args = p.parse_args()
    native = CambridgeGraph()
    doors, paths, gate = campus_geometries(args.official_access)
    # This endpoint is sourced directly from the gate crossing pathway geometry.
    gate_line = paths[36905][0]
    osm_gate = native.positions[631509365]
    osm_door = native.positions[11038367331]
    houghton_line = LineString([native.positions[n] for n in native.ways[34028157]["nodes"]])
    outcome = {"scope": "geometry audit, two travel direction hypotheses; no access or route certification",
               "gate_osm_poi_offset_m": math.dist(gate, osm_gate),
               "gate_official_crossing_offset_m": Point(gate).distance(LineString(gate_line)),
               "lamont_ne_to_osm_door_offset_m": math.dist(doors[1146], osm_door),
               "lamont_auto_to_osm_door_offset_m": math.dist(doors[1735], osm_door),
               "houghton_to_osm_footway_offset_m": Point(doors[1736]).distance(houghton_line),
               "route_from_official_gate_path_endpoints": []}
    for label, door in (("Lamont automatic",1735),("Houghton automatic",1736)):
        for endpoint in (0,-1):
            for bidirectional in (False,True):
                outcome["route_from_official_gate_path_endpoints"].append({
                    "door": label, "door_id": door, "start_path": 36905,
                    "endpoint": endpoint, "assumed_bidirectional": bidirectional,
                    "result": route_reachability(paths, gate_line[endpoint], doors[door], bidirectional=bidirectional)
                })
    args.json.write_text(json.dumps(outcome, indent=2), encoding="utf8")
    print(json.dumps({k:v for k,v in outcome.items() if not k.startswith("route")}))
    for row in outcome["route_from_official_gate_path_endpoints"]:
        print(row["door"], row["endpoint"], row["assumed_bidirectional"],
              row["result"]["distance_m"] if row["result"] else "no aligned path")


if __name__ == "__main__":
    main()
