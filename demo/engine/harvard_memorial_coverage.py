"""Identify the mapped river approach that lacks a checked campus connection."""
from shapely.geometry import LineString, Point

from harvard_eliot_house_advisory import URL
from harvard_graph import PROJECT


WAY = 1006227311
JFK_MAP = "e19e12197349bd7af432a4067a7eda683be5e7b883595dd0f52bd7abd98d9e0a"
MATCH_M = 3.0
# This mapped OSM way is a display and click-reference line only.
RIVER_PATH = (
    (-71.1216018, 42.3696207), (-71.1216396, 42.3696202), (-71.1218273, 42.3696139),
    (-71.121918, 42.3696189), (-71.1220493, 42.3696331), (-71.1221832, 42.369649),
    (-71.1222347, 42.3696556), (-71.1222817, 42.3696629), (-71.1223078, 42.3696674),
    (-71.1223348, 42.369672), (-71.1223667, 42.3696773), (-71.1223904, 42.3696787),
    (-71.122414, 42.3696758), (-71.1224344, 42.3696703),
)
RIVER_LINE = LineString([PROJECT.transform(*point) for point in RIVER_PATH])


def river_context(graph):
    if getattr(graph, "jfk_source", {}).get("sha256") == JFK_MAP and not graph.by_way.get(WAY):
        return {"coordinates": tuple(RIVER_LINE.coords), "source": URL}
    return None


def explain_origin(result, data, graph):
    if (result["status"] == "UNKNOWN_START" and river_context(graph)
            and RIVER_LINE.distance(Point(float(data["x"]), float(data["y"]))) <= MATCH_M):
        return {**result, "reason": (
            "This river-side path is mapped. A connection through the Memorial Drive works to the campus "
            "walking network remains unverified. Check the signs and select a connected sidewalk."
        ), "coverage_notice": {"scope": "memorial_river_approach", "source": URL}}
    return result
