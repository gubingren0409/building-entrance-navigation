"""Pair Dijkstra and A* feeders under identical street origins and gate rules."""
import argparse
import csv
from datetime import datetime, timedelta
from functools import partial
import json
import math
from pathlib import Path
from random import Random
from statistics import median, quantiles
from time import perf_counter_ns
from unittest.mock import patch

from harvard_live import GATE_TARGETS, LiveNavigation
from harvard_street_join import native_feeder_ancestors
from harvard_widener_check import CLOCK, set_calendar


class ExperimentClock(datetime):
    @classmethod
    def now(cls, zone):
        return CLOCK.astimezone(zone)


def origins(live):
    surveyed = live.surveyed
    native = live.nav.graph
    rows = []
    walking = {node for arc in native.arcs if not arc.stairs and not arc.restricted
               for node in (arc.start,arc.end)}
    for key, junction in sorted(surveyed.street_junctions.items()):
        street = junction.review.native_junction
        point = native.positions[street]
        regional = [node for node in walking
                    if 8 <= math.dist(point,native.positions[node]) <= 160
                    and surveyed.bind_local(*native.positions[node]) is None]
        regional.sort(key=lambda node:(math.dist(point,native.positions[node]),node))
        # Distance-stratified origins. Do not select by route existence or runtime.
        limit = min(15,len(regional))
        chosen = {regional[rank*len(regional)//limit] for rank in range(limit)}
        for node in sorted(chosen):
            x,y = native.positions[node]
            rows.append((key,node,{"x":x,"y":y,"identity":"visitor",
                                   "step_free":True,"building":GATE_TARGETS[key]}))
    return rows


def run(campus, out, rounds):
    live = LiveNavigation(campus_sources=campus)
    set_calendar(live,CLOCK,periods=[(CLOCK-timedelta(hours=1),CLOCK+timedelta(hours=1))])
    requests = origins(live)
    assert len(requests) >= 8
    original = live.surveyed.walk_from_map
    arms = ("dijkstra","astar","reachable_dijkstra")
    rng = Random(721)
    records = []
    preparation = []
    for _ in range(15):
        before = perf_counter_ns()
        native_feeder_ancestors(live.nav.graph,live.surveyed.street_junctions)
        preparation.append((perf_counter_ns()-before)/1_000_000)
    with patch("harvard_live.datetime",ExperimentClock):
        for repeat in range(rounds + 1):
            for gate,node,query in requests:
                order = rng.sample(arms,len(arms))
                paired = {}
                for arm in order:
                    config = partial(original,native_astar=arm=="astar",preflight=arm=="reachable_dijkstra")
                    with patch.object(live.surveyed,"walk_from_map",config):
                        before = perf_counter_ns()
                        response = live.plan(query)
                        body = json.dumps(response,ensure_ascii=False,allow_nan=False)
                        ms = (perf_counter_ns()-before)/1_000_000
                    paired[arm] = response
                    if repeat:
                        records.append({"repeat":repeat,"gate":gate,"osm_start":node,"arm":arm,"order":order.index(arm),
                                        "status":response["status"],"distance_m":response.get("distance_m"),
                                        "native_expanded":response.get("native_search_expanded"),
                                        "json_chars":len(body),"wall_ms":ms})
                baseline = paired["dijkstra"]
                for candidate in (paired["astar"],paired["reachable_dijkstra"]):
                    assert baseline["status"] == candidate["status"]
                    if baseline["status"]=="ROUTE":
                        assert math.isclose(baseline["distance_m"],candidate["distance_m"],abs_tol=1e-7)
                        assert baseline["door"]["node"] == candidate["door"]["node"]
                        assert baseline["street_junction"] == candidate["street_junction"]
                        assert baseline["gate_arc_ids"] == candidate["gate_arc_ids"]
                assert baseline == paired["reachable_dijkstra"]
    summary = {}
    for arm in arms:
        group = [row for row in records if row["arm"]==arm]
        samples = [row["wall_ms"] for row in group]
        expansions = [row["native_expanded"] for row in group if row["native_expanded"] is not None]
        passed = [row["wall_ms"] for row in group if row["status"] == "ROUTE"]
        refused = [row["wall_ms"] for row in group if row["status"] != "ROUTE"]
        summary[arm] = {"n":len(group),"route_n":len(expansions),"p50_ms":median(samples),
                        "p95_ms":quantiles(samples,n=100,method="inclusive")[94],
                        "p99_ms":quantiles(samples,n=100,method="inclusive")[98],
                        "p50_route_ms":median(passed) if passed else None,
                        "p50_refused_ms":median(refused) if refused else None,
                        "p50_expanded_on_route":median(expansions) if expansions else None}
    out.mkdir(parents=True,exist_ok=True)
    with (out/"street_feeder_latency.csv").open("w",encoding="utf-8",newline="") as fp:
        writer = csv.DictWriter(fp,fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    result = {"scope":"Fixed reviewed input and already constructed graph. Measures research route API and JSON serialization.",
              "requests_per_arm":len(requests),"repeats":rounds,"summary":summary,
              "static_reachability_build_p50_ms":median(preparation),
              "reachable_node_counts":{key:len(live.surveyed.feeder_ancestors[item.review.native_junction])
                                       for key,item in live.surveyed.street_junctions.items()}}
    (out/"street_feeder_latency.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--rounds",type=int,default=20)
    args = parser.parse_args()
    print(json.dumps(run(args.campus,args.output,args.rounds),indent=2))
