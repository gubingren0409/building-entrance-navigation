"""Convert Cambridge sidewalk centerlines to an isolated benchmark graph.

The city layer supplies geometry and feature types. Shared exact vertices
connect. Bidirectional walking is the controlled experimental assumption.
No turn, building-entry or live-access inference is made from this layer.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math

from harvard_graph import PROJECT


def build(data, bbox):
    nodes = {}
    projected = {}
    ways = []
    arcs = []
    types = Counter()
    for index, feature in enumerate(data["features"], 1):
        shape = feature["geometry"]
        if shape["type"] != "LineString":
            continue
        points = [tuple(p[:2]) for p in shape["coordinates"]]
        if bbox and not all(bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3] for lon, lat in points):
            continue
        ids = []
        for point in points:
            if point not in nodes:
                node = len(nodes) + 1
                nodes[point] = node
                projected[node] = PROJECT.transform(*point)
            ids.append(nodes[point])
        if len(set(ids)) < 2:
            continue
        kind = feature["properties"].get("TYPE") or "UNKNOWN"
        types[kind] += 1
        ways.append({"type": "way", "id": index, "nodes": ids, "tags": {"highway": "footway", "city_type": kind}})
        for u, v in zip(ids, ids[1:]):
            if u == v:
                continue
            length = math.dist(projected[u], projected[v])
            arcs.extend(([u, v, {"way": index, "weight": length}], [v, u, {"way": index, "weight": length}]))
    bounds = dict(minlon=min(x for x, _ in nodes), maxlon=max(x for x, _ in nodes),
                  minlat=min(y for _, y in nodes), maxlat=max(y for _, y in nodes))
    coords = [{"type": "node", "id": node, "lon": lon, "lat": lat} for (lon, lat), node in nodes.items()]
    return {"bounds": bounds, "elements": coords + ways}, arcs, dict(types)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("geojson", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--bbox", nargs=4, type=float)
    a = p.parse_args()
    raw = a.geojson.read_bytes()
    graph, arcs, types = build(json.loads(raw), a.bbox)
    a.out.mkdir(parents=True, exist_ok=False)
    (a.out/"nodes_and_ways.json").write_text(json.dumps(graph, separators=(",", ":")), encoding="utf8")
    (a.out/"graph.json").write_text(json.dumps(arcs, separators=(",", ":")), encoding="utf8")
    receipt = {"source": "https://www.cambridgema.gov/gis/gisdatadictionary/trans/trans_sidewalkcenterlines",
               "input_sha256": sha256(raw).hexdigest(), "features": types, "arcs": len(arcs),
               "bounds": graph["bounds"], "adjacency": "identical vertices only, experimental bidirectional arcs"}
    (a.out/"receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf8")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
