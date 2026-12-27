"""Exercise notice recovery in separate processes with controlled publisher updates."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from harvard_live import LiveNavigation
from harvard_notice_state import NoticeState
from harvard_notices import Claim, NY


PUBLISHER = "https://www.cambridgema.gov/departments/publicworks/news/controlled-restart-fixture"
BASE = datetime(2026, 12, 25, 12, tzinfo=NY)
MAP_START = 7924465565


def worker(campus, spec, live=None):
    midpoint = perf_counter_ns()
    if live is None:
        live = LiveNavigation(campus_sources=campus, notice_state_path=spec.get("database"))
    initialized = perf_counter_ns()
    now = datetime.fromisoformat(spec["time"])
    rows = []
    for event in spec["observations"]:
        source = PUBLISHER + event.get("document", "")
        checked = datetime.fromisoformat(event["checked"])
        value = Claim(
            event["target"] + ":gate", event["action"], event["target"], "gate", "foot",
            "announced", datetime.fromisoformat(event["start"]) if event["start"] else None,
            datetime.fromisoformat(event["end"]) if event.get("end") else None, "minute",
            "Maintenance", event.get("permission"), tuple(event.get("gates", [])), source, checked, None, 0, 20,
        )
        rows.append({"id": "notice-" + sha256(source.encode()).hexdigest()[:10],
                     "url": source, "discovered": True, "title": "Controlled walking notice",
                     "status": "FETCHED", "checked_at": checked,
                     "claims": [value]})
    if spec.get("calendar"):
        periods = [(now - timedelta(hours=1), now + timedelta(hours=1))]
        rows.append({"id": "D01", "url": "https://libcal.library.harvard.edu/hours/",
                     "status": "FETCHED", "checked_at": now, "claims": [],
                     "calendar": (now.date(), {"widener": periods})})
    if spec.get("terminate_before_commit"):
        connect = NoticeState._connect

        def traced_connection(state):
            connection = connect(state)
            connection.set_trace_callback(lambda statement: os._exit(91) if statement == "COMMIT" else None)
            return connection

        with patch.object(NoticeState, "_connect", traced_connection):
            live.accept_refresh(rows)
        raise AssertionError("The process did not exit before commit")
    watched = []
    if rows:
        live.accept_refresh(rows)
    if spec.get("check_dropped_index"):
        def unavailable(source):
            watched.append(source["url"])
            return {**source, "status": "UNAVAILABLE", "checked_at": now}

        live.sources = []
        with patch("harvard_live.INDEXES", ()), patch("harvard_live.check_source", unavailable):
            live.refresh()
    updated = perf_counter_ns()
    x, y = live.nav.graph.positions[MAP_START]
    requested = datetime.fromisoformat(spec["query_time"]) if spec.get("query_time") else now
    result = live.plan({"x": x, "y": y, "building": spec.get("building", "morgan_gate"),
                        "identity": "visitor", "step_free": True}, now=requested)
    planned = perf_counter_ns()
    status = result["source_status"]
    return {
        "pid": os.getpid(), "checked_at": now.isoformat(), "requested_at": requested.isoformat(),
        "status": result["status"],
        "distance_m": result.get("distance_m"), "sources": status["sources"],
        "events": status["events"], "pending_gates": status["pending_gates"],
        "upcoming": status["upcoming"], "schedule": status["schedule"],
        "read_failed": status.get("notice_state_unavailable", False), "watched": watched,
        "setup_ms": (initialized - midpoint) / 1e6,
        "refresh_ms": (updated - initialized) / 1e6, "plan_ms": (planned - updated) / 1e6,
    }


def event(action="CLOSE", start=BASE, end=None, *, checked=BASE, document="", **details):
    return {"action": action, "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None, "checked": checked.isoformat(), "document": document,
            "target": details.pop("target", "morgan_gate"), **details}


def run_checks(campus, directory):
    command = [sys.executable, "-B", str(Path(__file__).resolve()), str(campus), "--worker"]
    records = {}
    with TemporaryDirectory(prefix="controlled-notice-state-", dir=directory) as local:
        root = Path(local)

        def run(case, expected, when=BASE, observations=(), database="access", expected_exit=0, **options):
            spec = {"time": when.isoformat(), "observations": list(observations),
                    "database": str(root / (database + ".sqlite3")) if database else None, **options}
            result = subprocess.run(command, input=json.dumps(spec), text=True, capture_output=True, timeout=25)
            assert result.returncode == expected_exit, (case, result.returncode, result.stderr)
            if expected_exit:
                records[case] = {"exit_code": result.returncode, "database": database}
                return records[case]
            output = json.loads(result.stdout)
            assert output["status"] == expected, (case, output)
            records[case] = output
            return output

        minute = timedelta(minutes=1)
        initial = event(start=BASE - minute)
        reopen = event("REOPEN", BASE + minute, checked=BASE + minute, document="-reopened")
        traffic_scope = {**reopen, "permission": "staff_only", "document": "-different-permission"}
        run("empty_memory_control", "ROUTE", database=None)
        run("empty_database_waits_for_an_official_check", "NOTICE_REFRESH_PENDING", database="empty")
        run("commit_closure", "GATE_CLOSED", observations=[initial])
        after_restart = run("restart_with_no_listed_article", "GATE_CLOSED", BASE + minute, check_dropped_index=True)
        assert after_restart["watched"] == [PUBLISHER]
        run("different_permission_restore_is_rejected", "GATE_CLOSED", BASE + minute, [traffic_scope])
        run("separate_official_restore", "ROUTE", BASE + minute, [reopen])
        run("restart_with_restoration", "ROUTE", BASE + 2 * minute)
        run("older_closure_arrives_after_restore", "ROUTE", BASE + 2 * minute, [initial])
        run("new_restriction_is_still_applied", "GATE_CLOSED", BASE + 3 * minute,
            [event(start=BASE + 3 * minute, checked=BASE + 3 * minute, document="-new")])

        run("same_url_closure", "GATE_CLOSED", observations=[initial], database="same")
        run("same_url_restore", "ROUTE", BASE + minute, [{**reopen, "document": ""}], database="same")
        repeated = {**initial, "checked": (BASE + 2 * minute).isoformat()}
        run("same_url_old_content_is_returned_again", "ROUTE", BASE + 2 * minute, [repeated], database="same")

        run("commit_before_cutoff", "GATE_CLOSED",
            observations=[event(start=BASE - minute, end=BASE + 2 * minute)], database="cutoff")
        run("scheduled_end_during_outage", "GATE_ACCESS_UNCERTAIN", BASE + 5 * minute, database="cutoff")
        run("same_schedule_is_observed_after_end", "ROUTE", BASE + 5 * minute,
            [event(start=BASE - minute, end=BASE + 2 * minute, checked=BASE + 5 * minute)], database="cutoff")
        run("old_resolved_history_does_not_unlock_startup", "NOTICE_REFRESH_PENDING", BASE + 20 * minute,
            database="cutoff")

        run("commit_temp_closure", "GATE_CLOSED", observations=[initial], database="temp")
        run("record_temporary_restore", "ROUTE", BASE + minute,
            [event("REOPEN", BASE + minute, BASE + 6 * minute, checked=BASE + minute, document="-temporary")],
            database="temp")
        run("restart_inside_temporary_window", "ROUTE", BASE + 2 * minute, database="temp")
        run("restart_with_crossing_after_temporary_end", "RESTRICTION_DURING_WALK",
            BASE + 6 * minute - timedelta(seconds=25), database="temp")
        run("restart_at_temporary_end", "GATE_CLOSED", BASE + 6 * minute, database="temp")
        run("untimed_gate_restriction_report", "GATE_ACCESS_UNCERTAIN",
            observations=[event(start=None)], database="untimed")
        run("untimed_gate_restriction_after_restart", "GATE_ACCESS_UNCERTAIN", BASE + minute, database="untimed")
        warm = run("fresh_library_hours", "ENTRANCE_UNAVAILABLE", building="widener", calendar=True, database="calendar")
        assert warm["schedule"]["widener"] == "SCHEDULED_OPEN"
        cold_calendar = run("library_hours_require_a_new_fetch", "NOTICE_REFRESH_PENDING",
                            building="widener", database="calendar")
        assert cold_calendar["schedule"]["widener"] == "UNKNOWN"
        invisible = run("later_calendar_cannot_leak_into_earlier_query", "SCHEDULE_UNAVAILABLE",
                        building="widener", calendar=True, database=None, query_time=(BASE - minute).isoformat())
        assert invisible["schedule"]["widener"] == "UNKNOWN"

        run("commit_before_interrupted_write", "GATE_CLOSED", observations=[initial], database="abrupt")
        run("interrupted_restoration_commit", None, BASE + minute, [reopen],
            database="abrupt", expected_exit=91, terminate_before_commit=True)
        run("restart_after_interrupted_commit", "GATE_CLOSED", BASE + 2 * minute, database="abrupt")
        (root / "damaged.sqlite3").write_bytes(b"Controlled invalid SQLite fixture")
        run("unreadable_state_is_not_an_empty_state", "NOTICE_STATE_UNAVAILABLE", database="damaged")

        with ThreadPoolExecutor(max_workers=2) as pool:
            writer_a = pool.submit(run, "writer_one", "GATE_CLOSED", BASE, [initial], "parallel")
            writer_b = pool.submit(run, "writer_two", "GATE_CLOSED", BASE,
                                   [event(start=BASE - minute, document="-other", target="solomon_gate")],
                                   "parallel", building="solomon_gate")
            writer_a.result()
            writer_b.result()
        both = run("both_writes_preserved_after_restart", "GATE_CLOSED", BASE + minute, database="parallel")
        assert {claim["target"] for claim in both["events"]} == {"solomon_gate", "morgan_gate"}

        with subprocess.Popen([*command[:-1], "--watcher"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as watching:
            reader_pid = None

            def inspect(case, when, expected):
                nonlocal reader_pid
                data = {"database": str(root / "observer.sqlite3"), "time": when.isoformat(), "observations": []}
                watching.stdin.write(json.dumps(data) + "\n")
                watching.stdin.flush()
                output = json.loads(watching.stdout.readline())
                if reader_pid is None:
                    reader_pid = output["pid"]
                assert output["pid"] == reader_pid and output["status"] == expected, (case, output)
                records[case] = output

            try:
                inspect("existing_reader_starts_pending", BASE, "NOTICE_REFRESH_PENDING")
                writer = run("second_process_writes_for_reader", "GATE_CLOSED", BASE, [initial], "observer")
                assert writer["pid"] != reader_pid
                inspect("existing_reader_observes_new_closure", BASE, "GATE_CLOSED")
                run("second_process_restores_for_reader", "ROUTE", BASE + minute, [reopen], "observer")
                inspect("existing_reader_observes_new_restoration", BASE + minute, "ROUTE")
            finally:
                watching.stdin.write('{"stop":true}\n')
                watching.stdin.flush()
    return {"conditions": "Controlled official-shaped notice payloads, clocks, outage and process exit. "
                          "Real Harvard map geometry and the separately reviewed 2026 winter policy.",
            "cases": records}


def compare_cost(campus, directory):
    """Measure the same route and source update through the two state modes."""
    costs = {mode: {"commit_ms": [], "plan_ms": []} for mode in ("memory", "sqlite")}
    with TemporaryDirectory(prefix="notice-state-cost-", dir=directory) as local:
        sqlite_file = Path(local) / "performance.sqlite3"
        modes = {"memory": LiveNavigation(campus_sources=campus),
                 "sqlite": LiveNavigation(campus_sources=campus, notice_state_path=sqlite_file)}
        x, y = modes["memory"].nav.graph.positions[MAP_START]
        query = {"x": x, "y": y, "building": "morgan_gate", "identity": "visitor", "step_free": True}
        try:
            for repeat in range(104):
                checked = BASE + timedelta(seconds=repeat)
                restriction = Claim("solomon_gate:gate", "CLOSE", "solomon_gate", "gate", "foot",
                                    "announced", BASE, None, "minute", "Maintenance", None, (),
                                    PUBLISHER, checked, None, 0, 19)
                row = ({"id": "source-control", "url": PUBLISHER, "status": "FETCHED",
                        "checked_at": checked, "claims": [restriction]},)
                outputs = {}
                for mode in (tuple(modes) if repeat % 2 == 0 else tuple(reversed(modes))):
                    nav = modes[mode]
                    t0 = perf_counter_ns()
                    nav.accept_refresh(row)
                    t1 = perf_counter_ns()
                    result = nav.plan(query, now=checked)
                    t2 = perf_counter_ns()
                    assert result["status"] == "ROUTE"
                    outputs[mode] = result["route"], result["distance_m"], result["gate_legs"], result["events"]
                    if repeat >= 8:
                        costs[mode]["commit_ms"].append((t1 - t0) / 1e6)
                        costs[mode]["plan_ms"].append((t2 - t1) / 1e6)
                assert outputs["memory"] == outputs["sqlite"]
        finally:
            modes["sqlite"].notice_state.close()
        bytes_used = sqlite_file.stat().st_size

    def percentiles(samples):
        ordered = sorted(samples)
        return {"p50": median(samples), "p95": ordered[math.ceil(.95 * len(ordered)) - 1],
                "p99": ordered[math.ceil(.99 * len(ordered)) - 1]}

    return {"paired_samples": 96, "warmup": 8, "disk_bytes": bytes_used,
            "cost_ms": {mode: {key: percentiles(samples) for key, samples in rows.items()}
                        for mode, rows in costs.items()}, "raw_ms": costs,
            "scope": "Local source reconciliation/transaction and route API call. Web I/O and graph preparation separate."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--watcher", action="store_true")
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.campus, json.load(sys.stdin))))
    elif args.watcher:
        observer = None
        for line in sys.stdin:
            spec = json.loads(line)
            if spec.get("stop"):
                break
            if observer is None:
                observer = LiveNavigation(campus_sources=args.campus, notice_state_path=spec["database"])
            print(json.dumps(worker(args.campus, spec, observer)), flush=True)
    else:
        if args.output is None:
            parser.error("an output path is required")
        if args.measure:
            outcome = compare_cost(args.campus.resolve(), args.output.resolve().parent)
        else:
            outcome = run_checks(args.campus.resolve(), args.output.resolve().parent)
        args.output.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
        print(outcome["cost_ms"] if args.measure else f"{len(outcome['cases'])} verified process scenarios")
