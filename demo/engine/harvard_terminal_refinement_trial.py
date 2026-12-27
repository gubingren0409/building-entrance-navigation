"""Compare the prior and new audited exterior stops under the same route inputs."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from shapely.geometry import LineString, Point

import harvard_live as live
from harvard_notices import NY


CLOCK = datetime(2026, 12, 26, 12, tzinfo=NY)
LAMONT_START = (325857.2603848012, 4693349.983372017)


def run(args):
    old_source = args.baseline.read_bytes()
    old = ModuleType("baseline_surveyed_approach")
    exec(compile(old_source, str(args.baseline), "exec"), old.__dict__)
    options = {"campus_sources": args.campus, "crosswalk_network": args.crosswalks,
               "jfk_network": args.jfk, "yard_connector": args.yard}
    with patch.object(live, "SurveyedApproach", old.SurveyedApproach):
        baseline = live.LiveNavigation(**options)
    candidate = live.LiveNavigation(**options)
    window = [(CLOCK - timedelta(hours=1), CLOCK + timedelta(hours=2))]
    for service in (baseline, candidate):
        service.rows = ({"id": "D01", "status": "FETCHED", "checked_at": CLOCK, "claims": (),
                         "calendar": (CLOCK.date(), dict.fromkeys(("lamont", "widener", "houghton"), window))},)
    origin_widener = candidate.surveyed.graph.positions[candidate.surveyed.morgan_threshold]
    origin_houghton = LAMONT_START
    evidence = {}
    for building, origin, threshold, outline in (
        ("lamont", LAMONT_START, 1735, 29634503),
        ("widener", origin_widener, 1727, 29725638),
        ("houghton", origin_houghton, 1736, 29633581),
    ):
        query = {"x": origin[0], "y": origin[1], "building": building, "identity": "harvard_id",
                 "step_free": True, "preferred_door": threshold}
        before = baseline.plan(query, now=CLOCK)
        after = candidate.plan(query, now=CLOCK)
        assert before["status"] == after["status"] == "ROUTE", (building, before, after)
        assert before["door"]["node"] == after["door"]["node"] == threshold
        assert before["arrival_scope"] == after["arrival_scope"]
        if building == "lamont":
            assert .28 < after["door_gap_m"] < .31 and 1 < before["door_gap_m"] < 1.02
            assert after["route"][:-1] == before["route"]
            assert not candidate.nav.graph.polygon(outline).intersects(LineString(after["route"][-2:]))
            assert abs(Point(before["route"][-1]).distance(Point(after["route"][-1]))
                       - (after["distance_m"] - before["distance_m"])) < .00001
        else:
            assert (before["door_gap_m"], before["route"], before["distance_m"]) == (
                after["door_gap_m"], after["route"], after["distance_m"])
        evidence[building] = {"query": query, "prior": before, "current": after}
    unauthorized = candidate.plan({**evidence["lamont"]["query"], "identity": "visitor"}, now=CLOCK)
    assert unauthorized["status"] != "ROUTE"
    return {"prior_source_sha256": sha256(old_source).hexdigest(),
            "clock": CLOCK.isoformat(), "calendar_is_controlled": True, "permissions_verified_on_site": False,
            "lamont_visitor": unauthorized["status"], "by_building": evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "baseline", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    result = run(args)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    for key, pair in result["by_building"].items():
        print(key, round(pair["prior"]["door_gap_m"], 6), round(pair["current"]["door_gap_m"], 6))
