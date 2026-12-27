"""Replay the published crossing plan over mapped approaches and controlled access."""
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import argparse
import json

from harvard_crosswalk_network import BRATTLE_CROSSINGS
from harvard_live import LiveNavigation
from harvard_navigation import encode_claim
from harvard_notices import Claim, at, extract
from harvard_sources import PageText


def load_notice(folder, source):
    html = folder / (source["text"].removesuffix(".txt") + ".html")
    archived = folder / "e06_replay_notice.json"
    if not html.is_file():
        receipt = json.loads(archived.read_bytes())
        assert receipt["source_sha256"] == source["sha256"]
        claim = receipt["claim"]
        for field in ("start", "end", "published_at", "observed_at"):
            if claim[field] is not None:
                claim[field] = datetime.fromisoformat(claim[field])
        claim["gates"] = tuple(claim["gates"])
        claim["rain_date"] = date.fromisoformat(claim["rain_date"]) if claim["rain_date"] else None
        return Claim(**claim)
    raw = html.read_bytes()
    assert sha256(raw).hexdigest() == source["sha256"]
    parser = PageText()
    parser.feed(raw.decode("utf-8", errors="replace"))
    claims = [claim for claim in extract(parser.text(), source["url"])
              if claim.target == "crosswalks" and claim.action == "CLOSE" and claim.start and claim.end]
    assert len(claims) == 1, claims
    receipt = {"source_sha256": source["sha256"], "claim": encode_claim(claims[0])}
    archived.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return claims[0]


def replay(folder, campus):
    source = json.loads((folder / "e06_receipt.json").read_bytes())
    notice = load_notice(folder, source)
    day = notice.start.date()
    live = LiveNavigation(campus_sources=campus, crosswalk_network=folder / "brattle_reviewed_osm.json")
    assert set(live.surveyed.street_junctions) == {"Morgan Gate", "Solomon Gate"}
    template = live.yard_policy
    controlled = replace(template, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                         public_from=day, public_through=day, observed=day,
                         data={**template.data, "status_basis": "Controlled Yard access for the replay."})
    graph = live.nav.graph
    source_node = 7628615011
    x, y = graph.positions[source_node]
    request = {"x": x, "y": y, "building": "widener", "identity": "harvard_id", "step_free": False}
    frames = []

    def prepare(when, event=notice):
        live.accept_refresh((
            {"id": "E06", "url": source["url"], "status": "FETCHED", "checked_at": when, "claims": [event]},
            {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
             "checked_at": when, "claims": [], "calendar": (day, {"widener": [(at(day, time(6)), at(day, time(23)))]})},
        ))

    with patch.object(live.yard_review, "load", return_value=controlled):
        for case, when in (("before", notice.start - timedelta(minutes=10)),
                           ("scheduled_closure", notice.start + timedelta(minutes=2)),
                           ("after_scheduled_end", notice.end + timedelta(minutes=1))):
            prepare(when)
            result = live.plan(request, now=when)
            assert result["status"] == "ROUTE", (case, result)
            used = {graph.arcs[i].way for i in result["native_arc_ids"]}
            applied, status = live.snapshot(when)
            assert not set(result["native_arc_ids"]) & applied.closed_arcs
            assert len(status["restriction_lines"]) == (2 if case == "scheduled_closure" else 0)
            if case == "scheduled_closure":
                assert not used & BRATTLE_CROSSINGS and 945154758 in used
                step_free = live.plan({**request, "step_free": True}, now=when)
                assert step_free["status"] != "ROUTE"
                false_baseline = frozenset(graph.by_way[816847830] | graph.by_way[817122396])
                with patch.object(live, "snapshot", side_effect=lambda moment: (
                    replace(applied, closed_arcs=false_baseline), status
                )):
                    wrong = live.plan(request, now=when)
                assert wrong["status"] != "ROUTE"
            else:
                assert used & BRATTLE_CROSSINGS
            frames.append({"case": case, "time": when.isoformat(), "closed_arc_ids": sorted(applied.closed_arcs),
                           "native_ways": sorted(used), "result": result})
            if case == "before":
                imminent = notice.start - timedelta(seconds=20)
                prepare(imminent)
                overlap = live.plan(request, now=imminent)
                assert overlap["status"] == "ROUTE" and overlap["planned_avoidance"], overlap
                assert not overlap["source_status"]["restriction_lines"]
                assert overlap["door"]["node"] == result["door"]["node"]
                assert not set(overlap["native_arc_ids"]) & graph.reviewed_crosswalk_arcs
    assert frames[0]["result"]["route"] == frames[2]["result"]["route"]
    assert overlap["route"] == frames[1]["result"]["route"]
    return {"source": source["url"], "source_sha256": source["sha256"], "footway_graph": graph.version,
            "conditions": {"closure": "published schedule, actual execution unobserved",
                           "map": "archived OSM December 2026 and independently reviewed Harvard paths",
                           "access": "historical library opening, Yard public window and identity controlled"},
            "start_node": source_node, "step_free_control": step_free["status"],
            "coarse_location_negative_control": {"closed_ways": [816847830, 817122396], "status": wrong["status"]},
            "upcoming_conflict_control": overlap["status"], "upcoming_alternate": overlap, "frames": frames}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk_evidence", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = replay(args.crosswalk_evidence, args.campus)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print([(row["case"], row["result"]["distance_m"], row["result"]["door"]["label"]) for row in result["frames"]])
