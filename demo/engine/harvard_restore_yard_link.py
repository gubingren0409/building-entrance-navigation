"""Reacquire the exact reviewed Yard walking alignment from its publisher."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pyproj import Transformer

from harvard_graph import CambridgeGraph
from harvard_official_alignment import features
from harvard_street_join import NATIVE_VERSION
from harvard_surveyed_approach import SurveyedApproach
from harvard_yard_connector import REVIEWED_LINES, WALKING_SOURCE, geometry_digest


def fetch_json(url):
    limit = 2 * 1024 * 1024
    with urlopen(Request(url, headers={"User-Agent": "Harvard pedestrian navigation review"}), timeout=25) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The publisher response exceeds the expected size")
    result = json.loads(data)
    if "error" in result:
        raise ValueError("Harvard's map service did not return a walking route")
    return result, {"url": url, "sha256": sha256(data).hexdigest(), "bytes": len(data),
                    "fetched_utc": datetime.now(timezone.utc).isoformat()}


def restore(campus, output):
    service, mode_receipt = fetch_json(WALKING_SOURCE + "?f=pjson")
    walking, = [mode for mode in service["supportedTravelModes"] if mode["name"] == "Walking"]
    points = [features(campus, "widener_pathways.json")[36957]["geometry"]["paths"][0][0],
              features(campus, "functionally_accessible_pathways.json")[36905]["geometry"]["paths"][0][-1]]
    mercator = Transformer.from_crs(4326, 3857, always_xy=True)
    positions = [mercator.transform(*(round(value, 10) for value in point[:2])) for point in points]
    directions = []
    for mode, expected_oids, stops in (("morgan_solomon", [36956, 36747], positions),
                                       ("solomon_morgan", [36747, 36956], positions[::-1])):
        stop_doc = {"spatialReference": {"wkid": 3857}, "features": [
            {"geometry": {"x": x, "y": y}, "attributes": {"Name": str(i)}} for i, (x, y) in enumerate(stops)
        ]}
        query = {"f": "json", "stops": json.dumps(stop_doc, separators=(",", ":")), "outSR": 3857,
                 "travelMode": json.dumps(walking, separators=(",", ":")), "findBestSequence": "false",
                 "returnStops": "true", "returnRoutes": "true", "returnDirections": "true",
                 "outputLines": "esriNAOutputLineTrueShape", "directionsLengthUnits": "esriNAUMeters",
                 "ignoreInvalidLocations": "false"}
        doc, receipt = fetch_json(WALKING_SOURCE + "/solve?" + urlencode(query))
        route = doc["routes"]
        feature, = route["features"]
        shape, = feature["geometry"]["paths"]
        stop_attrs = [stop["attributes"] for stop in doc["stops"]["features"]]
        steps = (item["attributes"].get("text", "").casefold() for item in doc["directions"][0]["features"])
        if (route["spatialReference"]["wkid"] not in {3857, 102100}
                or geometry_digest([p[:2] for p in shape]) != REVIEWED_LINES[mode]
                or [a["SourceOID"] for a in stop_attrs] != expected_oids or any(a["Status"] for a in stop_attrs)
                or not any("stairs" in instruction for instruction in steps)):
            raise ValueError("Harvard's walking route has changed and needs a new independent review")
        directions.append({"direction": mode, "source_3857_vertices": [p[:2] for p in shape],
                           "publisher_source_receipt": receipt})
    reviewed = {"source": WALKING_SOURCE, "source_profile_receipt": mode_receipt,
                "frozen_osm_graph_sha256": NATIVE_VERSION, "directions": directions}
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".json", delete=False) as stream:
        staged = Path(stream.name)
        stream.write(json.dumps(reviewed, indent=2).encode())
    try:
        checked = SurveyedApproach(campus, CambridgeGraph(), staged)
        if not checked.yard_connector_arcs:
            raise ValueError("The restored walking link has no verified campus arcs")
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)
    return len(checked.yard_connector_arcs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(f"Verified {restore(args.campus, args.output)} directed campus arcs in {args.output}")
