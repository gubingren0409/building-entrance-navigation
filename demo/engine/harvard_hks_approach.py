"""Route within the independently surveyed Eliot–Wexner walking chain."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from shapely.geometry import LineString, Point
from shapely.ops import substring

from harvard_graph import PROJECT
from harvard_hks_access import BELFER, TAUBMAN


WEXNER_DOOR = 1808
BUILDING_DOORS = (1773, 1758, WEXNER_DOOR)
CLOSURE_DOORS = {BELFER: 1773, TAUBMAN: 1758}
PATHS = (34734, 33357, 34745, 33321, 33323, 34736, 34691)
PUBLIC_START = (-71.12124524987848, 42.37142850058854)
PATH_RECEIPT = "60d7bc5ef92c52a936c6802be8d2b699ec657cf2416401de3a7d1bfc32020189"
DOOR_RECEIPT = "246315fbeb8fa6f214b76f69073ecf98283853591f5fa48829baed85f9b63342"
ON_WALKWAY_M = 0.65


def reviewed_features(file, digest):
    content = file.read_bytes()
    if sha256(content).hexdigest() != digest:
        raise ValueError("The HKS campus geometry does not match its independently reviewed edition")
    return {row["properties"]["objectid"]: row for row in json.loads(content)["features"]}


class HKSApproach:
    def __init__(self, directory):
        directory = Path(directory)
        paths = reviewed_features(directory / "independent_hks_pathways.geojson", PATH_RECEIPT)
        entries = reviewed_features(directory / "independent_poi.geojson", DOOR_RECEIPT)
        self.doors = {key: PROJECT.transform(*entries[key]["geometry"]["coordinates"]) for key in BUILDING_DOORS}
        endpoint = tuple(entries[WEXNER_DOOR]["geometry"]["coordinates"])
        accumulated = [endpoint]
        for key in reversed(PATHS):
            feature = paths[key]
            geometry, metadata = feature["geometry"], feature["properties"]
            if (geometry["type"] != "LineString" or metadata["pathway_type"] != 1
                    or metadata["accessible"] != "Yes" or metadata["access_wheelchair"] != 1):
                raise ValueError("An independently reviewed HKS walking link has changed type")
            coords = list(map(tuple, geometry["coordinates"]))
            if coords[-1] == accumulated[-1]:
                coords.reverse()
            if len(coords) < 2 or coords[0] != accumulated[-1]:
                raise ValueError("The Eliot link must share the exact surveyed vertex")
            accumulated.extend(coords[1:])
        # The publisher directions explicitly describe walking from Eliot Street into the courtyard.
        forward = list(reversed(accumulated))
        if len(forward) < 3 or forward[1] != PUBLIC_START:
            raise ValueError("The surveyed path lost its reviewed public-side start")
        self.points = [PROJECT.transform(*point) for point in forward[1:]]
        self.line = LineString(self.points)
        if not self.line.is_simple or self.points[-1] != self.doors[WEXNER_DOOR]:
            raise ValueError("The mapped approach must end at the surveyed Wexner exterior door")
        self.focus = [*self.points, *(self.doors[key] for key in CLOSURE_DOORS.values())]

    def access_view(self, policy, arrival, identity):
        result = policy.view(arrival, identity)
        for item in result["restrictions"]:
            object_id = CLOSURE_DOORS[item["target"]]
            item.update(map_object=object_id, point=self.doors[object_id])
        return result

    def route(self, x, y):
        if not (isfinite(x) and isfinite(y)):
            raise ValueError("Choose a finite map location")
        origin = Point(x, y)
        if self.line.distance(origin) > ON_WALKWAY_M:
            return None
        # Snap to the marked path selected by the user. This never connects another map graph.
        section = substring(self.line, self.line.project(origin), self.line.length)
        return list(section.coords), section.length
