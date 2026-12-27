"""Paired request-local binding and feeder-search trials on the actual navigation service."""
import argparse
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from collections import defaultdict
from contextlib import ExitStack, closing
from http.client import HTTPConnection
import json
import math
from pathlib import Path
import random
import statistics
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch
import csv

from harvard_brattle_replay import load_notice
from harvard_live import LiveNavigation
from harvard_moving_origin_trial import at_node, follow
from harvard_notices import at
from harvard_replanning import Replanner


@dataclass(frozen=True)
class Frame:
    case: str
    when: datetime
    data: dict
    open_libraries: bool = True


PRODUCT = {"existing": False, "request_bindings": True}
FACTORIAL = {
    "dijkstra_repeat": (False, False), "dijkstra_suffix": (False, True),
    "astar_repeat": (True, False), "astar_suffix": (True, True),
}


class ClockedNavigation(LiveNavigation):
    def plan(self, data, *, now=None):
        return super().plan(data, now=self.current_time if now is None else now)


def replay_source(service, frame, claim):
    when = frame.when
    service.current_time = when
    day = when.date()
    hours = [(at(day, time(6)), at(day, time(23)))] if frame.open_libraries else []
    service.accept_refresh((
        {"id": "E06", "url": claim.source, "status": "FETCHED", "checked_at": when, "claims": [claim]},
        {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/",
         "status": "FETCHED", "checked_at": when, "claims": [], "calendar": (day, {
             building: hours for building in ("widener", "lamont", "houghton")})},
    ))


def origin_frames(graph, closures, claim):
    point = graph.positions[7628615011]
    before = claim.start - timedelta(minutes=8)
    active = claim.start + timedelta(minutes=2)
    restored = claim.end + timedelta(minutes=1)

    def frame(label, when, xy=point, building="widener", identity="harvard_id", step_free=False, open_libraries=True):
        return Frame(label, when, {"x": xy[0], "y": xy[1], "building": building,
                                  "identity": identity, "step_free": step_free}, open_libraries)

    path = graph.search(at_node(graph, 7628615011), {4503189159}, closures)
    assert path and len(path.edges) > 6
    moving = [frame(item.name, active + timedelta(seconds=index + 1), item.start.point)
              for index, item in enumerate(follow(graph, path, closures, limit=4))]
    polygon = graph.polygon(29725638).representative_point()
    return [
        frame("open", before),
        frame("unchanged", before + timedelta(seconds=1)),
        frame("imminent", claim.start - timedelta(seconds=20)),
        frame("active", active),
        *moving,
        frame("visitor_denial", active + timedelta(minutes=1), identity="visitor"),
        frame("step_free", active + timedelta(minutes=2), step_free=True),
        frame("invalid_origin", active + timedelta(minutes=3), (polygon.x, polygon.y)),
        frame("yard_outside_gate", active + timedelta(minutes=4), graph.positions[4503189159],
              building="morgan_gate", identity="visitor"),
        frame("reopened", restored),
        frame("reopened_lamont", restored + timedelta(seconds=6), building="lamont"),
        frame("reopened_houghton", restored + timedelta(seconds=7), building="houghton", identity="visitor"),
        frame("calendar_closed", restored + timedelta(seconds=9), open_libraries=False),
    ]


def apply_factorial(service, astar, moving_suffix):
    """Hold same-origin reuse constant and replace only the experimental street-prefix policy."""
    surveyed = service.surveyed
    for junction in surveyed.street_junctions.values():
        goal = junction.review.native_junction
        for step_free in (False, True):
            surveyed.native_planners[(goal, step_free, astar)] = Replanner(
                surveyed.native, astar=astar, joint=True, reuse=True, moving_suffix=moving_suffix)
    original = surveyed.walk_from_map

    def walk(*args, **kwargs):
        kwargs["native_astar"] = astar
        return original(*args, **kwargs)

    surveyed.walk_from_map = walk


def historical_yard(service, day):
    policy = service.yard_policy
    return replace(policy, start=at(day, time()), end=at(day + timedelta(days=1), time()),
                   public_from=day, public_through=day, observed=day,
                   data={**policy.data, "status_basis": "Controlled replay of library and Yard access"})


def solve(service, frame, claim, http):
    began = perf_counter_ns()
    began_cpu = process_time_ns()
    replay_source(service, frame, claim)
    updated = perf_counter_ns()
    if http is None:
        result = service.plan(frame.data)
        output = json.dumps(result, allow_nan=False)
        assert output
    else:
        with closing(HTTPConnection("127.0.0.1", http.server_port, timeout=5)) as connection:
            connection.request("POST", "/walk/plan", body=json.dumps(frame.data),
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            output = response.read()
            assert response.status == 200, (frame.case, response.status, output)
            result = json.loads(output)
    elapsed = perf_counter_ns() - began
    return result, elapsed / 1e6, (updated - began) / 1e6, (process_time_ns() - began_cpu) / 1e6


def check(output, reference, *, exact):
    event = output.get("source_status", {})
    for key in ("revision", "evaluated_at", "schedule", "events"):
        assert event.get(key) == reference.get("source_status", {}).get(key), key
    if exact:
        assert output == reference
    assert output["status"] == reference["status"]
    if output["status"] == "ROUTE":
        for key in ("door", "start", "gate_names", "arrival_scope", "stairs_on_route"):
            assert output.get(key) == reference.get(key), key
        assert math.isclose(output["distance_m"], reference["distance_m"], rel_tol=0, abs_tol=1e-7)
        blocked = {e for line in event["restriction_lines"] for e in line["native_arc_ids"]}
        assert not blocked.intersection(output.get("native_arc_ids", output.get("arc_ids", ())))


def instrument_bind_calls(factory, options, frames, claim):
    """Count calls outside latency measurements, with a full result equality check."""
    reports = []
    references = []
    for arm, enabled in PRODUCT.items():
        service = factory(**options, reuse_start_binding=enabled)
        policy = historical_yard(service, claim.start.date())
        with ExitStack() as stack:
            stack.enter_context(patch.object(service.yard_review, "load", return_value=policy))
            native = stack.enter_context(patch.object(service.nav.graph, "bind", wraps=service.nav.graph.bind))
            surveyed = stack.enter_context(patch.object(service.surveyed, "bind_local", wraps=service.surveyed.bind_local))
            attempts = stack.enter_context(patch.object(service, "route_candidate", wraps=service.route_candidate))
            for index, frame in enumerate(frames):
                before = native.call_count, surveyed.call_count, attempts.call_count
                replay_source(service, frame, claim)
                result = service.plan(frame.data)
                if len(references) == index:
                    references.append(result)
                else:
                    check(result, references[index], exact=True)
                changed = (native.call_count - before[0], surveyed.call_count - before[1], attempts.call_count - before[2])
                if enabled:
                    assert max(changed[:2]) <= 1
                reports.append({"arm": arm, "case": frame.case, "native_bind_calls": changed[0],
                                "surveyed_bind_calls": changed[1], "route_candidate_calls": changed[2],
                                "status": result["status"]})
    return reports, references


def run(factory, options, frames, claim, arms, repeats, mode, http=None, state_dir=None):
    records = []
    references = []
    rng = random.Random(20826)
    shuffled = list(arms)
    for repetition in range(repeats):
        rng.shuffle(shuffled)
        for arm in shuffled:
            started = perf_counter_ns()
            factorial = arm in FACTORIAL
            database = state_dir / f"{arm}-{repetition}.sqlite3" if state_dir is not None else None
            service = factory(**options, reuse_start_binding=bool(PRODUCT.get(arm)), moving_origin=factorial,
                              notice_state_path=database)
            if factorial:
                apply_factorial(service, *FACTORIAL[arm])
            policy = historical_yard(service, claim.start.date())
            setup_ms = (perf_counter_ns() - started) / 1e6
            if http is not None:
                http.clocked_navigation = service
            with ExitStack() as stack:
                if service.notice_state:
                    stack.callback(service.notice_state.close)
                stack.enter_context(patch.object(service.yard_review, "load", return_value=policy))
                for index, frame in enumerate(frames):
                    result, latency, update, cpu = solve(service, frame, claim, http)
                    if len(references) == index:
                        references.append(result)
                    else:
                        check(result, references[index], exact=not factorial)
                    records.append({
                        "mode": mode, "run": repetition, "step": index, "case": frame.case, "arm": arm,
                        "wall_ms": latency, "source_update_ms": update, "request_ms": latency - update, "cpu_ms": cpu,
                        "warm": index > 0, "setup_ms": setup_ms if index == 0 else None,
                        "native_expanded": result.get("native_search_expanded"), "status": result["status"],
                        "native_reuse": result.get("native_reuse"), "distance_m": result.get("distance_m"),
                        "geometry_matches_reference": result.get("route") == references[index].get("route"),
                    })
    return records


def loopback_trial(options, frames, claim, repeats):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from start import Handler, ThreadingHTTPServer

    class ReplayHandler(Handler):
        def walking(self):
            return self.server.clocked_navigation

        def log_message(self, *_):
            pass

    with TemporaryDirectory(prefix="harvard_loopback_trial_") as temporary, ThreadingHTTPServer(
            ("127.0.0.1", 0), ReplayHandler) as http:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            return run(ClockedNavigation, options, frames, claim, PRODUCT, repeats, "loopback_http", http, Path(temporary))
        finally:
            http.shutdown()
            worker.join()


def measure_prefix_phases(options, frames, claim):
    """Attribute costs in a separate instrumented run, outside the paired latency runs."""
    trace = []
    for arm, (astar, suffix) in FACTORIAL.items():
        service = ClockedNavigation(**options, moving_origin=True, reuse_start_binding=False)
        apply_factorial(service, astar, suffix)
        totals = defaultdict(int)
        planners = service.surveyed.native_planners
        targets = frozenset(key[0] for key in planners)
        graph_search = service.nav.graph.search

        def timed_search(start, goals, *args, **kwargs):
            if not goals or not set(goals) <= targets:
                return graph_search(start, goals, *args, **kwargs)
            began = perf_counter_ns()
            try:
                return graph_search(start, goals, *args, **kwargs)
            finally:
                totals["prefix_graph_search_ns"] += perf_counter_ns() - began
                totals["prefix_search_calls"] += 1

        def timed_route(original):
            def run_route(query, overlay):
                began = perf_counter_ns()
                try:
                    return original(query, overlay)
                finally:
                    totals["prefix_planner_ns"] += perf_counter_ns() - began
                    totals["prefix_planner_calls"] += 1
            return run_route

        with ExitStack() as stack:
            stack.enter_context(patch.object(service.yard_review, "load",
                                             return_value=historical_yard(service, claim.start.date())))
            stack.enter_context(patch.object(service.nav.graph, "search", side_effect=timed_search))
            for planner in planners.values():
                stack.enter_context(patch.object(planner, "route", side_effect=timed_route(planner.route)))
            for frame in frames:
                totals.clear()
                result, wall_ms, _, _ = solve(service, frame, claim, None)
                prefix_millis = totals["prefix_planner_ns"] / 1e6
                search_millis = totals["prefix_graph_search_ns"] / 1e6
                trace.append({"arm": arm, "case": frame.case, "status": result["status"],
                              "output_prefix_reuse": result.get("native_reuse"), "service_ms": wall_ms,
                              "prefix_planner_ms": prefix_millis, "prefix_search_ms": search_millis,
                              "prefix_other_ms": prefix_millis - search_millis, **totals})
    return trace


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["mode"], row["arm"])].append(row)
    summaries = []
    for (mode, arm), group in sorted(groups.items()):
        latency = sorted(row["wall_ms"] for row in group)
        request = sorted(row["request_ms"] for row in group)
        warm = [row["wall_ms"] for row in group if row["warm"]]
        setup = [row["setup_ms"] for row in group if row["setup_ms"] is not None]
        searches = [row["native_expanded"] for row in group if row["native_expanded"] is not None]
        hit = [row["wall_ms"] for row in group if row["native_reuse"] == "certified_suffix"]
        missed = [row["wall_ms"] for row in group if row["native_reuse"] is None]
        summaries.append({
            "mode": mode, "arm": arm, "n": len(group),
            "p50_ms": statistics.median(latency), "p95_ms": latency[math.ceil(0.95 * len(latency)) - 1],
            "p99_ms": latency[math.ceil(0.99 * len(latency)) - 1],
            "request_p50_ms": statistics.median(request),
            "request_p95_ms": request[math.ceil(0.95 * len(request)) - 1],
            "request_p99_ms": request[math.ceil(0.99 * len(request)) - 1],
            "warm_p50_ms": statistics.median(warm), "median_setup_ms": statistics.median(setup),
            "median_event_update_ms": statistics.median(row["source_update_ms"] for row in group),
            "median_cpu_ms": statistics.median(row["cpu_ms"] for row in group),
            "mean_native_expanded": statistics.mean(searches) if searches else None,
            "suffix_hits": len(hit), "suffix_hit_p50_ms": statistics.median(hit) if hit else None,
            "suffix_hit_p95_ms": sorted(hit)[math.ceil(0.95 * len(hit)) - 1] if hit else None,
            "no_reuse_p50_ms": statistics.median(missed),
            "no_reuse_p95_ms": sorted(missed)[math.ceil(0.95 * len(missed)) - 1],
            "statuses": {name: sum(row["status"] == name for row in group)
                         for name in sorted({row["status"] for row in group})},
        })
    return summaries


def paired_binding_deltas(rows):
    output = {}
    for mode in ("service_binding", "loopback_http"):
        runs = defaultdict(dict)
        for row in rows:
            if row["mode"] == mode:
                runs[(row["run"], row["step"])][row["arm"]] = row["request_ms"]
        if not runs:
            continue
        deltas = defaultdict(list)
        for (run, _), arms in runs.items():
            deltas[run].append(arms["request_bindings"] - arms["existing"])
        batch = [statistics.median(differences) for differences in deltas.values()]
        rng = random.Random(200826)
        bootstrap = sorted(statistics.median(rng.choices(batch, k=len(batch))) for _ in range(2000))
        output[mode] = {"paired_calls": len(runs), "paired_runs": len(batch),
                        "median_of_run_median_delta_ms": statistics.median(batch),
                        "smaller_than_baseline_runs": sum(delta < 0 for delta in batch),
                        "bootstrap_95_percent_interval_ms": [bootstrap[49], bootstrap[1949]],
                        "bootstrap_unit": "whole replay run, fixed event and origin sequence",
                        "paired_metric": "request wall time after source ingestion"}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--yard-connector", type=Path)
    parser.add_argument("--repeats", type=int, default=23)
    parser.add_argument("--http-repeats", type=int, default=15)
    parser.add_argument("--product-only", action="store_true", help="Repeat the binding comparison without the search factorial")
    args = parser.parse_args()
    options = {"crosswalk_network": (args.crosswalk / "brattle_reviewed_osm.json").resolve(),
               "campus_sources": args.campus.resolve(), "jfk_network": args.jfk.resolve(),
               "yard_connector": args.yard_connector.resolve() if args.yard_connector else None}
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    receipt = json.loads((args.crosswalk / "e06_receipt.json").read_bytes())
    claim = load_notice(args.crosswalk, receipt)
    graph_case = LiveNavigation(**options)
    frames = origin_frames(graph_case.nav.graph, graph_case.nav.brattle_arcs, claim)
    counts, references = instrument_bind_calls(ClockedNavigation, options, frames, claim)
    inputs = [{"case": frame.case, "when": frame.when.isoformat(),
               "request": frame.data, "open_libraries": frame.open_libraries} for frame in frames]
    (output / "request_frames.json").write_text(json.dumps(inputs, indent=2), encoding="utf-8")
    (output / "reference_responses.json").write_text(json.dumps(references, indent=2), encoding="utf-8")
    rows = run(ClockedNavigation, options, frames, claim, PRODUCT, args.repeats, "service_binding")
    if not args.product_only:
        rows.extend(run(ClockedNavigation, options, frames, claim, FACTORIAL, args.repeats, "service_factorial"))
        diagnostic = measure_prefix_phases(options, frames, claim)
        (output / "prefix_timing_instrumented.json").write_text(json.dumps(diagnostic, indent=2), encoding="utf-8")
    if args.http_repeats:
        rows.extend(loopback_trial(options, frames, claim, args.http_repeats))
    with (output / "latency.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "graph_version": graph_case.nav.graph.version, "graph_vertices": len(graph_case.nav.graph.vertices),
        "directed_arcs": len(graph_case.nav.graph.arcs), "yard_connector_enabled": bool(args.yard_connector),
        "official_source": receipt["url"], "clock": "historical replay", "permissions_and_calendars": "controlled",
        "total_timed_rows": len(rows), "unique_request_frames": len(frames), "seed": 20826,
        "summary": summary(rows), "binding_calls_without_timer": counts,
        "paired_binding_deltas": paired_binding_deltas(rows),
    }
    (output / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"{len(rows)} measured results on {len(frames)} frame templates, with exact binding parity")


if __name__ == "__main__":
    main()
