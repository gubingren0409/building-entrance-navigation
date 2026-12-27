"""Compare cold refresh schedules with the same official source observations."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from unittest.mock import patch

import harvard_live as live
from harvard_notices import NY


STREET_NODE = 8729088294
MODES = {"sequential_5": (5, False), "overlap_5": (5, True), "overlap_7": (7, True)}


def run(args, mode, captured, now=None, delay_scale=1.0):
    records, commits = [], []
    original_source, original_index = live.check_source, live.discover
    with TemporaryDirectory() as folder:
        walk = live.LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                                   jfk_network=args.jfk, yard_connector=args.yard,
                                   notice_state_path=Path(folder) / "notices.sqlite3")
        origin = walk.nav.graph.positions[STREET_NODE]
        data = {"building": "yard_entry", "x": origin[0], "y": origin[1], "identity": "visitor",
                "step_free": False, "preferred_yard_gate": "dexter_gate"}
        original_accept = walk.accept_refresh
        clock_start = perf_counter()

        def record(kind, key, fn):
            start = perf_counter()
            if now is None:
                value = fn()
                captured[(kind, key)] = value, perf_counter() - start
            else:
                value, latency = captured[(kind, key)]
                sleep(latency * delay_scale)
            row = value[0] if kind == "directory" else value
            records.append({"key": key, "kind": kind, "start_s": start - clock_start,
                            "finish_s": perf_counter() - clock_start, "http_result": row["status"],
                            "content_sha256": row.get("hash")})
            return value

        def accept(rows):
            original_accept(rows)
            result = walk.plan(data, now=now)
            yard = result.get("source_status", {}).get("yard_access") or {}
            commits.append({"elapsed_s": perf_counter() - clock_start,
                            "rows": [row["id"] for row in rows], "route_status": result["status"],
                            "gate": result.get("gate_names"), "meters": result.get("distance_m"),
                            "public_source_check": yard.get("public_source_check", {}).get("status")})

        try:
            workers, overlap = MODES[mode]
            with patch.object(live, "check_source", lambda spec: record("source", spec["id"], lambda: original_source(spec))), \
                    patch.object(live, "discover", lambda spec: record("directory", spec[0], lambda: original_index(spec))), \
                    patch.object(walk, "accept_refresh", accept):
                walk.refresh(workers=workers, overlap_discovery=overlap)
            route = next((commit for commit in commits if commit["route_status"] == "ROUTE"), None)
            return {"mode": mode, "first_route_s": route["elapsed_s"] if route else None,
                    "full_refresh_s": perf_counter() - clock_start, "commits": commits, "requests": records}
        finally:
            walk.notice_state.close()


def summarize(replays, key):
    values = [r[key] for r in replays if r[key] is not None]
    if len(values) < 2:
        return {"count": len(values), "p50_s": median(values) if values else None, "p95_s": None}
    return {"count": len(values), "p50_s": median(values), "p95_s": quantiles(values, n=100, method="inclusive")[94]}


def main(args):
    capture = {}
    old = run(args, "sequential_5", capture)
    print("Official network baseline", old["first_route_s"], old["full_refresh_s"], flush=True)
    replay_clock = datetime.now(NY)
    current = run(args, "overlap_7", {})
    print("Official network candidate", current["first_route_s"], current["full_refresh_s"], flush=True)
    args.output.write_text(json.dumps({"live": [old, current]}, indent=2), encoding="utf8")
    replays = {mode: [] for mode in MODES}
    signature = [(c["route_status"], c["gate"], c["meters"], c["public_source_check"]) for c in old["commits"]]
    for i in range(args.repeats):
        for mode in (list(MODES) if i % 2 == 0 else list(reversed(MODES))):
            result = run(args, mode, capture, replay_clock, args.delay_scale)
            actual = [(c["route_status"], c["gate"], c["meters"], c["public_source_check"]) for c in result["commits"]]
            if actual != signature:
                raise AssertionError((mode, actual, signature))
            replays[mode].append(result)
    summary = {mode: {metric: summarize(rows, metric) for metric in ("first_route_s", "full_refresh_s")}
               for mode, rows in replays.items()}
    args.output.write_text(json.dumps({"live": [old, current], "replay_clock": replay_clock.isoformat(),
                                       "delay_scale": args.delay_scale, "replays": replays, "summary": summary},
                                      indent=2), encoding="utf8")
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--delay-scale", type=float, default=.025)
    args = parser.parse_args()
    if args.repeats < 2 or args.delay_scale <= 0:
        parser.error("Replay needs two repetitions and a positive delay scale")
    main(args)
