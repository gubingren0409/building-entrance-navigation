"""Time source interpretation, state update, point binding, routing and output together."""
import argparse
import csv
import json
import math
from pathlib import Path
import random
from time import perf_counter_ns

from harvard_navigation import Navigation
from harvard_notices import extract
from harvard_replay import local


def phases(nav, text, url, optimized):
    events = [("17:55", "initial"), ("18:10", "restricted"), ("18:12", "restricted"),
              ("18:30", "reopened"), ("18:33", "reopened"), ("19:00", "reopened")]
    rows = []
    start = nav.graph.positions[688404542]
    assume = (11038367331,8723387678)
    for clock, state_label in events:
        now = local("2026-10-30T"+clock)
        begin = perf_counter_ns()
        claims = [c for c in extract(text, url) if c.scope == "area"]
        bound1 = perf_counter_ns()
        state = nav.state(claims, now, historical_boundary=True, replay=True)
        bound2 = perf_counter_ns()
        result = nav.plan(*start, "lamont", "harvard_id", state, preferred=11038367331,
                          experimental_doors=assume, optimize=optimized)
        bound3 = perf_counter_ns()
        encoded = json.dumps(result, allow_nan=False).encode()
        end = perf_counter_ns()
        rows.append({"clock": clock, "scene": state_label, "status": result["status"],
                     "entry": result.get("door",{}).get("node"), "meters": result.get("distance_m"),
                     "detect_ns": bound1-begin,"state_ns":bound2-bound1,"plan_ns":bound3-bound2,
                     "json_ns":end-bound3,"elapsed_ns":end-begin,"bytes":len(encoded),
                     "reuse":result.get("route_reused",False),"arcs":result.get("arc_ids")})
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    p.add_argument("csv",type=Path)
    p.add_argument("--rounds",type=int,default=16)
    a=p.parse_args()
    source=next(row for row in json.loads((a.evidence/"inspected_source_excerpts.json").read_bytes()) if row["id"]=="E08")
    nav=Navigation()
    rng=random.Random(1477)
    table=[]
    for repeat in range(a.rounds):
        order=[False,True]
        rng.shuffle(order)
        group={}
        for position, optimized in enumerate(order):
            nav.optimized.last=None
            rows=phases(nav,source["text"],source["url"],optimized)
            group[optimized]=rows
            table.extend({"repeat":repeat,"order":position,"optimized":optimized,**row} for row in rows)
        for a_row,b_row in zip(group[False],group[True]):
            assert a_row["status"]==b_row["status"]=="ROUTE"
            assert a_row["entry"]==b_row["entry"]
            assert math.isclose(a_row["meters"],b_row["meters"],abs_tol=1e-6)
            assert a_row["arcs"]==b_row["arcs"]
    with a.csv.open("w",newline="",encoding="utf8") as stream:
        out=csv.DictWriter(stream,fieldnames=list(table[0]))
        out.writeheader()
        out.writerows(table)
    print(len(table),"timed retrospective snapshot pipelines")


if __name__ == "__main__":
    main()
