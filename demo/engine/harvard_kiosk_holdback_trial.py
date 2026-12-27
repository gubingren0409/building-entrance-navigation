"""Paired cold requests on the reviewed Harvard graph with one delayed publisher."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, process_time, sleep
from unittest.mock import patch

import harvard_live as live
from harvard_notices import NY
from harvard_project_feed import project_notices
from harvard_public_yard import parse_visit_period, VISITOR_SOURCE_ID
from harvard_winter_entry_trial import CASES


NOW = datetime(2026, 12, 26, 12, tzinfo=NY)
VISITOR = ("The Harvard University Visitor Center is closed for winter recess from December 24 through January 3. "
           "During this time Harvard Yard remains open to the public.")


def fixture(source, outcome, *, checked=NOW):
    key = source["id"]
    unavailable = (key == "D01" or key == live.KIOSK_SOURCE_ID and outcome == "unavailable"
                   or key not in {VISITOR_SOURCE_ID, live.KIOSK_SOURCE_ID} and outcome == "no_core")
    base = {**source, "checked_at": checked, "status": "UNAVAILABLE" if unavailable else "FETCHED"}
    if unavailable:
        return {**base, "error": "Controlled retrieval failure"}
    base = {**base, "claims": [], "calendar": None}
    if key == VISITOR_SOURCE_ID:
        body = VISITOR.replace("January 3", "January 2") if outcome == "visitor_conflict" else VISITOR
        base["visit_public_window"] = parse_visit_period(body)
        base["hash"] = sha256(body.encode()).hexdigest()
    if key == live.KIOSK_SOURCE_ID:
        start = "1 PM" if outcome == "future" else "10 AM"
        body = ("<div id='tabs-1'><h2>December 26, 2026 Update</h2>"
                "<p>Project work continues.</p>")
        if outcome in {"active", "future", "prior"}:
            body += ("<p>The Super Crosswalks will be closed on December 26, 2026, from "
                     f"{start} to 3 PM for resurfacing.</p>")
        body += "</div>"
        _, base["claims"], base["section_count"], _ = project_notices(body, source["url"], checked)
        base["hash"] = sha256(body.encode()).hexdigest()
        assert bool(base["claims"]) == (outcome in {"active", "future", "prior"})
    return base


def signature(result):
    return {k: result.get(k) for k in ("status", "gate_selection", "gate_names", "door", "distance_m", "route",
                                       "arc_ids", "native_arc_ids", "gate_arc_ids", "revalidate_at")}


def setup(args, db):
    return live.LiveNavigation(campus_sources=args.campus, crosswalk_network=args.crosswalks,
                               jfk_network=args.jfk, yard_connector=args.yard, notice_state_path=db)


def run(args, mode, outcome, delay):
    early = mode == "scoped"
    with TemporaryDirectory(prefix="harvard-kiosk-holdback-") as tmp:
        prepare = perf_counter()
        walk = setup(args, Path(tmp) / "notices.sqlite3")
        preparation = perf_counter() - prepare
        kiosk = next(spec for spec in walk.sources if spec["id"] == live.KIOSK_SOURCE_ID)
        if outcome == "prior":
            walk.accept_refresh((fixture(kiosk, outcome, checked=NOW - timedelta(minutes=25)),))
        requests = {}
        for label, node, step_free in CASES:
            x, y = walk.nav.graph.positions[node]
            requests[label] = {"x": x, "y": y, "building": live.YARD_ENTRY, "identity": "visitor",
                               "step_free": step_free, "preferred_yard_gate": "dexter_gate"}
        observation = NOW + timedelta(seconds=1)
        rows = {spec["id"]: fixture(spec, "clear" if outcome == "prior" else outcome) for spec in walk.sources}
        began, controlled_other, first_commit, done = Event(), Event(), Event(), Event()
        completions = {}
        commit_costs = []
        errors = []
        refresh_finished = None
        accept = walk.accept_refresh
        total_start = perf_counter()
        cpu_start = process_time()

        def fetch(spec):
            key = spec["id"]
            if key == live.KIOSK_SOURCE_ID:
                began.set()
                sleep(delay)
            else:
                sleep(.01)
                if outcome == "other_pending" and key == VISITOR_SOURCE_ID:
                    if not controlled_other.wait(3):
                        raise TimeoutError("The other-source holdback did not end")
            completions[key] = perf_counter() - total_start
            return rows[key]

        def discover(spec):
            return {"id": spec[0], "url": spec[1], "checked_at": NOW, "status": "FETCHED", "claims": []}, []

        def record_commit(batch):
            start = perf_counter()
            accept(batch)
            commit_costs.append({"seconds": perf_counter() - start, "at": perf_counter() - total_start})
            first_commit.set()

        def refresh():
            nonlocal refresh_finished
            try:
                walk.refresh(early_kiosk_route=early)
            except Exception as error:
                errors.append(error)
            finally:
                refresh_finished = perf_counter() - total_start
                done.set()

        def request(data):
            start = perf_counter()
            result = walk.plan(data, now=observation)
            json.dumps(result, ensure_ascii=False, allow_nan=False)
            finish = perf_counter()
            return {"seconds": finish - start, "at": finish - total_start, "route": signature(result),
                    "pending_scope": result["source_status"].get("route_checked_while_pending")}

        with patch.object(live, "check_source", fetch), patch.object(live, "discover", discover), \
                patch.object(walk, "accept_refresh", record_commit):
            worker = Thread(target=refresh)
            worker.start()
            try:
                assert began.wait(2)
                sleep(.043)
                initial = {label: request(data) for label, data in requests.items()}
                assert live.KIOSK_SOURCE_ID not in completions, "Kiosk completed before controlled queries"
                controlled_other.set()
                assert first_commit.wait(4), ("Fixed source commit did not finish", errors)
                fixed_ready = {label: request(data) for label, data in requests.items()}
                assert done.wait(4), "Refresh did not finish"
                assert not errors, errors
                final = {label: request(data) for label, data in requests.items()}
                for label in requests:
                    if initial[label]["route"]["status"] == "ROUTE":
                        assert initial[label]["route"] == final[label]["route"], (outcome, label)
                        assert initial[label]["route"] == fixed_ready[label]["route"], (outcome, label)
                cpu_seconds = process_time() - cpu_start
            finally:
                controlled_other.set()
                worker.join(5)
                if not worker.is_alive():
                    walk.notice_state.close()

    return {"method": mode, "outcome": outcome, "imposed_kiosk_wait_s": delay, "graph_version": walk.nav.graph.version,
            "graph_and_store_setup_s": preparation, "queries_during_hold": initial,
            "queries_after_fixed_commit": fixed_ready, "queries_after_refresh": final, "process_cpu_s": cpu_seconds,
            "commit_costs": commit_costs, "source_completed_at_s": completions, "full_refresh_s": refresh_finished}


def distribution(values):
    p = quantiles(values, n=100, method="inclusive")
    return {"n": len(values), "p50_s": median(values), "p95_s": p[94], "p99_s": p[98]}


def evaluate(args):
    timed = ("clear", "active", "future", "unavailable")
    pairs = []
    for outcome in (*timed, "prior", "visitor_conflict", "no_core", "other_pending"):
        count = args.repetitions if outcome in timed else 1
        for repeat in range(count):
            methods = ("full", "scoped") if repeat % 2 == 0 else ("scoped", "full")
            pair = {mode: run(args, mode, outcome, args.delay) for mode in methods}
            before, after = pair["full"], pair["scoped"]
            for label, final in before["queries_after_refresh"].items():
                assert final["route"] == after["queries_after_refresh"][label]["route"], (outcome, label)
                pending = after["queries_during_hold"][label]
                if outcome not in timed:
                    assert not pending["pending_scope"], (outcome, label)
            pairs.append(pair)
            print(outcome, repeat, sum(bool(c["pending_scope"]) for c in after["queries_during_hold"].values()), flush=True)

    latency = {}
    for label, _, _ in CASES:
        eligible = [p for p in pairs if p["scoped"]["queries_during_hold"][label]["pending_scope"]]
        if eligible:
            latency[label] = {
                "first_usable_full_s": distribution([p["full"]["queries_after_fixed_commit"][label]["at"] for p in eligible]),
                "first_usable_scoped_s": distribution([p["scoped"]["queries_during_hold"][label]["at"] for p in eligible]),
                "certificate_and_response_s": distribution([
                    p["scoped"]["queries_during_hold"][label]["seconds"] for p in eligible]),
            }
    cohort = {}
    for mode in ("full", "scoped"):
        runs = [p[mode] for p in pairs]
        requests = [(r["queries_during_hold"][label], fixed) for r in runs
                    for label, fixed in r["queries_after_fixed_commit"].items()]
        routes = [early["at"] if early["route"]["status"] == "ROUTE" else fixed["at"]
                  for early, fixed in requests if fixed["route"]["status"] == "ROUTE"]
        cohort[mode] = {"at_probe": sum(q[0]["route"]["status"] == "ROUTE" for q in requests),
                        "available_at_fixed_commit": len(routes), "usable_route_latency": distribution(routes),
                        "full_refresh": distribution([r["full_refresh_s"] for r in runs]),
                        "graph_and_store_setup": distribution([r["graph_and_store_setup_s"] for r in runs]),
                        "process_cpu": distribution([r["process_cpu_s"] for r in runs])}
    return {"clock": NOW.isoformat(), "source_bodies_are_controlled": True, "graph_and_yard_policy_are_reviewed": True,
            "query_count_per_mode": len(pairs) * len(CASES), "paired_scenarios": len(pairs),
            "early_route_latency": latency, "cohort": cohort, "pairs": pairs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalks", "jfk", "yard", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--repetitions", type=int, default=6)
    parser.add_argument("--delay", type=float, default=.35)
    args = parser.parse_args()
    if args.repetitions < 2 or args.delay <= .1:
        parser.error("Use more than one repeat and a hold of more than 0.1 s")
    trial = evaluate(args)
    args.output.write_text(json.dumps(trial, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(trial["early_route_latency"], indent=2))
