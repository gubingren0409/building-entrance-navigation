"""Restore the independently reviewed, stairs-dependent Harvard Yard path."""
from hashlib import sha256
import json
import math
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import polygonize

from harvard_graph import INVERSE, PROJECT


YARD_RELATION = 17336107
YARD_SNAPSHOT_SHA256 = "d57ce8ad9ce6068163a3ff2fc6b0e676f72769abd2cf967cae5ec862626c4fd9"
WALKING_SOURCE = "https://mapprod.cadm.harvard.edu/server/rest/services/routing/route_pedestrian_hu/NAServer/Route"
REVIEWED_LINES = {
    "morgan_solomon": "628feaf6c86204b908ac9e8b999b2b9816e1f69f458c9218f3da30ecdde436cf",
    "solomon_morgan": "029e6cda9c2b3454f23ed9b5e47421c1c66c1735e255d678cbfa0f06a6303865",
}
YARD_WALKING_WAY = -1
SEAM_TOLERANCE_M = .0001
TO_LOCAL = Transformer.from_crs(3857, 26919, always_xy=True)


def geometry_digest(points):
    stable = [[round(v * 10000) for v in point] for point in points]
    return sha256(json.dumps(stable, separators=(",", ":")).encode()).hexdigest()


def load_yard_area():
    raw = Path(__file__).with_name("harvard_yard_perimeter.json").read_bytes()
    if sha256(raw).hexdigest() != YARD_SNAPSHOT_SHA256:
        raise ValueError("The reviewed OpenStreetMap Yard boundary has changed")
    rows = json.loads(raw)["elements"]
    relation, = [row for row in rows if row["type"] == "relation" and row["id"] == YARD_RELATION]
    points = {row["id"]: PROJECT.transform(row["lon"], row["lat"]) for row in rows if row["type"] == "node"}
    ways = {row["id"]: row["nodes"] for row in rows if row["type"] == "way"}
    boundary, = polygonize([LineString([points[node] for node in ways[member["ref"]]])
                            for member in relation["members"] if member["role"] == "outer"])
    if not boundary.is_valid:
        raise ValueError("The reviewed Yard boundary must form a valid area")
    return boundary


def add_reviewed_connector(path, native, yard, nodes, ways, arcs, morgan, solomon):
    """Use the university path at the two audited anchors only."""
    review = json.loads(path.read_bytes())
    directions = {row["direction"]: row["source_3857_vertices"] for row in review["directions"]}
    if (set(directions) != REVIEWED_LINES.keys() or len(review["directions"]) != 2
            or review["frozen_osm_graph_sha256"] != getattr(native, "reviewed_native_version", native.version)):
        raise ValueError("The published Yard walking link was reviewed on another graph or profile")
    threshold_rows = {row["id"]: row for row in nodes if row["id"] in {morgan, solomon}}
    anchors = [PROJECT.transform(threshold_rows[node]["lon"], threshold_rows[node]["lat"])
               for node in (morgan, solomon)]
    lines = []
    for direction, digest in REVIEWED_LINES.items():
        source_points = directions[direction]
        if geometry_digest(source_points) != digest:
            raise ValueError("The reviewed publisher walking geometry has changed")
        projected = [TO_LOCAL.transform(*point) for point in source_points]
        ends = anchors if direction == "morgan_solomon" else anchors[::-1]
        if any(math.dist(a, b) > SEAM_TOLERANCE_M for a, b in zip(ends, (projected[0], projected[-1]))):
            raise ValueError("A Yard walking link endpoint no longer meets its surveyed junction")
        line = LineString([ends[0], *projected[1:-1], ends[1]])
        if (not line.is_simple or not yard.covers(line)
                or any(line.intersects(native.obstacles[i]) for i in native.obstacle_index.query(line))
                or any(line.intersects(native.boundaries[i]) for i in native.boundary_index.query(line))):
            raise ValueError("The reviewed walking link intersects an obstacle or leaves Harvard Yard")
        lines.append(line)
    if (abs(lines[0].length - lines[1].length) > SEAM_TOLERANCE_M
            or lines[0].hausdorff_distance(lines[1]) > SEAM_TOLERANCE_M):
        raise ValueError("Publisher paths disagree about the bidirectional walking alignment")

    # Both directions follow the same path. Share the forward vertices so that
    # a tap on the path has legal candidates in both directions.
    points = list(lines[0].coords)
    ids = [morgan]
    for x, y in points[1:-1]:
        node = len(nodes) + 1
        lon, lat = INVERSE.transform(x, y)
        nodes.append({"type": "node", "id": node, "lat": lat, "lon": lon})
        ids.append(node)
    ids.append(solomon)
    ways.append({"type": "way", "id": YARD_WALKING_WAY, "nodes": ids, "tags": {"highway": "footway"}})
    for u, v, a, b in zip(ids[:-1], ids[1:], points[:-1], points[1:], strict=True):
        data = {"way": YARD_WALKING_WAY, "weight": math.dist(a, b), "step_free_unverified": True}
        arcs.extend(([u, v, data], [v, u, data]))
