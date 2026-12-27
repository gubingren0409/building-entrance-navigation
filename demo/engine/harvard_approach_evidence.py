"""Advisory approach locations. No new door, route arc or access permission."""
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path

import networkx as nx
from shapely.geometry import Point, LineString
from shapely.ops import substring
from harvard_graph import PROJECT

DEMO = Path(__file__).resolve().parents[1]
SNAPSHOT = "e46af4925a868cbb2bc8f57db0499a57b24658e860d868a6c7501269ad74d0ee"


@lru_cache(maxsize=1)
def campus_tips():
    # The Harvard map snapshot stays outside the public source tree.
    try:
        raw = (DEMO / "local/harvard-walkways.json").read_bytes()
    except OSError:
        return None
    if sha256(raw).hexdigest() != SNAPSHOT:
        return None
    net = nx.Graph()
    for item in json.loads(raw)["features"]:
        for line in item["geometry"]["paths"]:
            if len(line) < 2:
                continue
            pts = [PROJECT.transform(*p[:2]) for p in line]
            a, b = (tuple(round(v, 2) for v in p) for p in (pts[0], pts[-1]))
            if a != b:
                net.add_edge(a, b, points=pts, oid=item["attributes"]["objectid"])
    tips = []
    for component in nx.connected_components(net):
        if len(component) < 4:
            continue
        for a in component:
            if net.degree(a) != 1:
                continue
            path = net[a][next(iter(net[a]))]
            pts = path["points"]
            line = LineString(pts if math.dist(pts[0], a) <= .02 else pts[::-1])
            tips.append((a, path["oid"], line))
    return tips


@lru_cache(maxsize=16)
def building_tips(graph, way):
    building = graph.polygon(way)
    wall = building.exterior
    items = []
    for a, oid, line in campus_tips() or ():
        pt = Point(a)
        gap = wall.distance(pt)
        if gap > 3:
            continue
        # Reject competing buildings, including those outside the destination list.
        if any(not graph.obstacles[i].equals(building)
               and graph.obstacles[i].exterior.distance(pt) < gap + .5
               for i in graph.obstacle_index.query(pt.buffer(gap + .5))):
            continue
        probe = line.interpolate(min(2.5, line.length))
        gain = wall.distance(probe) - gap
        if building.contains(probe) or gain < .2:
            continue
        items.append((gap - .15 * gain, oid, a, line))
    result = []
    for _, oid, point, line in sorted(items):
        if all(math.dist(point, item["point"]) > 2.5 for item in result):
            result.append(dict(point=point, source="campus", object_id=oid,
                               path=list(substring(line, 0, min(12, line.length)).coords)))
    return result


def candidates(graph, way, regions, registered):
    """Same three-place budget as the experiment. Only corroborate existing doors."""
    ranked = list(building_tips(graph, way)[:3])
    for _, evidence in regions:
        if len(ranked) >= 3:
            break
        if evidence["detector"] != "approach":
            continue
        p = evidence["center"]
        if all(math.dist(p, r["point"]) >= 2.5 for r in ranked):
            ranked.append(dict(point=p, source="image"))
    result = []
    for item in ranked:
        near = [d["node"] for d in registered if math.dist(d["point"], item["point"]) <= 3]
        result.append(dict(item, nearby_node=near[0] if len(near) == 1 else None))
    return result
