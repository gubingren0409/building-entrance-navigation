"""Compare automatic and reviewed activation of the archived Brattle notice."""
import argparse
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
from datetime import date, time, timedelta
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
import csv
import json

from harvard_brattle_replay import load_notice
from harvard_live import LiveNavigation
from harvard_notices import at
from harvard_reviewed_footway import load_reviewed_footway


# Fixed from the independent source/graph audit, without the automatic classifier.
CHAINS = {
    816847830: (7628615012, 286557845, 11630710824, 7629147387),
    945154756: (7628615011, 13927836746, 11630710825, 8750149712),
}
DAY = date(2026, 10, 1)
START = at(DAY, time(7))
END = at(DAY, time(15))


def write_manifest(folder, crosswalk, graph):
    receipt = json.loads((crosswalk / "e06_receipt.json").read_bytes())
    copy_name = receipt["text"].removesuffix(".txt") + ".html"
    copyfile(crosswalk / copy_name, folder / copy_name)
    triples = {(way, u, v) for way, nodes in CHAINS.items()
               for a, b in zip(nodes, nodes[1:]) for u, v in ((a, b), (b, a))}
    arcs = [{"id": arc.id, "way": arc.way, "from": arc.start, "to": arc.end}
            for arc in graph.arcs if (arc.way, arc.start, arc.end) in triples]
    assert len(arcs) == len(triples) == 12
    ledger = {
        "schema": 1, "graph_version": graph.version, "provenance": "historical_replay",
        "closures": [{
            "id": "cambridge-e06-brattle-2026-10-01",
            "label": "Brattle Street crosswalks", "reason": "Crosswalk resurfacing",
            "action": "CLOSE", "mode": "foot", "certainty": "bounded_schedule", "arcs": arcs,
            "start": START.isoformat(), "end": END.isoformat(), "rain_date_unconfirmed": "2026-10-02",
            "source": receipt["url"], "retrieved_from": receipt["final_url"],
            "source_sha256": receipt["sha256"], "source_copy": copy_name,
            "source_excerpt": "both Super Crosswalks will be closed at the same time while this work is underway.",
            "observed_at": receipt["checked_at"],
            "reviewed_at": "2026-12-26T02:40:00+00:00",
            "reviewer": "independent spatial audit in reviewed_ingress_spatial_independent",
        }],
    }
    path = folder / "brattle_reviewed_historical.json"
    path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    return path, ledger


def publish(nav, when, source, claim=None):
    claims = [claim] if claim is not None else []
    day = when.date()
    nav.accept_refresh((
        {"id": "E06", "url": source, "status": "FETCHED", "checked_at": when, "claims": claims},
        {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
         "checked_at": when, "claims": [], "calendar": (day, {"widener": [(at(day, time(6)), at(day, time(23)))]})},
    ))


def trial(crosswalk, campus, output, jfk):
    options = {"crosswalk_network": crosswalk / "brattle_reviewed_osm.json", "campus_sources": campus,
               "jfk_network": jfk}
    automatic = LiveNavigation(**options)
    graph = automatic.nav.graph
    path, ledger = write_manifest(output, crosswalk, graph)
    reviewed = LiveNavigation(**options, reviewed_footway=path, reviewed_replay=True)
    source = json.loads((crosswalk / "e06_receipt.json").read_bytes())
    claim = load_notice(crosswalk, source)
    assert (claim.start, claim.end) == (START, END)
    manual = reviewed.reviewed_footway[0]
    expected_arcs = manual.mask.affected_arcs
    template = automatic.yard_policy
    policy = replace(template, start=at(DAY, time()), end=at(DAY + timedelta(days=2), time()),
                     public_from=DAY, public_through=DAY + timedelta(days=1), observed=DAY,
                     data={**template.data, "status_basis": "Controlled access for archived notice replay."})
    cases = []
    moments = (
        ("before", START - timedelta(minutes=10)), ("imminent", START - timedelta(seconds=20)),
        ("includes_start", START), ("during", START + timedelta(minutes=2)),
        ("before_end", END - timedelta(seconds=1)), ("excludes_end", END),
        ("after", END + timedelta(minutes=1)), ("rain_date_unconfirmed", START + timedelta(days=1)),
    )
    with patch.object(automatic.yard_review, "load", return_value=policy), patch.object(
            reviewed.yard_review, "load", return_value=policy):
        for label, when in moments:
            publish(automatic, when, source["url"], claim)
            publish(reviewed, when, source["url"])
            expected = expected_arcs if START <= when < END else frozenset()
            for origin, node in (("affected", 7628615011), ("unaffected", 4503189159)):
                x, y = graph.positions[node]
                data = {"x": x, "y": y, "building": "widener", "identity": "harvard_id", "step_free": False}
                a_state, _ = automatic.snapshot(when)
                r_state, _ = reviewed.snapshot(when)
                a = automatic.plan(data, now=when)
                r = reviewed.plan(data, now=when)
                assert a_state.closed_arcs == r_state.closed_arcs == expected
                assert a["status"] == r["status"] == "ROUTE", (label, origin, a.get("reason"), r.get("reason"))
                assert a["route"] == r["route"] and a["door"]["node"] == r["door"]["node"]
                used = set(r.get("native_arc_ids", r.get("arc_ids", ())))
                assert not used & expected
                predicted = label == "imminent" and origin == "affected"
                assert bool(a.get("planned_avoidance")) == bool(r.get("planned_avoidance")) == predicted
                if predicted:
                    assert not used & expected_arcs
                if origin == "affected" and (expected or predicted):
                    assert 945154758 in {graph.arcs[edge].way for edge in used}
                cases.append({"window": label, "origin": origin, "time": when.isoformat(),
                              "expected_closed": sorted(expected), "automatic_closed": sorted(a_state.closed_arcs),
                              "reviewed_closed": sorted(r_state.closed_arcs), "departure_avoidance": predicted,
                              "meters": a["distance_m"], "door": a["door"]["node"],
                              "automatic": a, "reviewed": r})
        # Inject a short, separate blocker to test that removing it does not clear the automatic owner.
        cut = START + timedelta(minutes=1)
        shortened = replace(manual, mask=replace(manual.mask, end=cut))
        overlapping = LiveNavigation(**options, reviewed_footway=path, reviewed_replay=True)
        publish(overlapping, START, source["url"], claim)
        with patch.object(overlapping, "reviewed_footway", (shortened,)):
            assert overlapping.snapshot(cut - timedelta(seconds=1))[0].closed_arcs == expected_arcs
            assert overlapping.snapshot(cut)[0].closed_arcs == expected_arcs
            assert overlapping.snapshot(END)[0].closed_arcs == expected_arcs
            publish(overlapping, END, source["url"], claim)
            assert not overlapping.snapshot(END)[0].closed_arcs
        overlap = {"shortened_reviewed_expires_at": cut.isoformat(), "automatic_expires_at": END.isoformat(),
                   "still_closed_after_first_expiry": sorted(expected_arcs), "stale_after_both_end": sorted(expected_arcs),
                   "after_both_end_and_source_check": [],
                   "classification": "controlled overlap, separate automatic and reviewed owners"}
    rejected = malformed_controls(path, ledger, graph)
    return {"source": source["url"], "source_sha256": source["sha256"], "graph_version": graph.version,
            "scopes": {"field_state": "unverified", "library_and_yard_access": "controlled",
                       "rain_contingency": "mentioned, no activation", "waiting": "not evaluated",
                       "official_historical_positive_sources": 1, "route_departure_pairs": len(cases)},
            "cases": cases, "overlap": overlap, "rejections": rejected,
            "live_source_policy": simulated_live_source_policy(output, ledger, options)}


def simulated_live_source_policy(output, ledger, options):
    """Use only controlled input to test a refresh, a changed copy and restart."""
    with TemporaryDirectory(dir=output) as temporary, ExitStack() as stack:
        folder = Path(temporary)
        value = deepcopy(ledger)
        value["provenance"] = "reviewed_official_schedule"
        row = value["closures"][0]
        row.update(observed_at=(START - timedelta(minutes=3)).isoformat(),
                   reviewed_at=(START - timedelta(minutes=2)).isoformat())
        copyfile(output / row["source_copy"], folder / row["source_copy"])
        path = folder / "controlled.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        configured = {**options, "reviewed_footway": path, "notice_state_path": folder / "notice.sqlite"}
        service = LiveNavigation(**configured)
        stack.callback(service.notice_state.close)
        watch, = [item for item in service.sources if item.get("reviewed_watch")]
        expected = service.reviewed_footway[0].mask.affected_arcs
        assert not service.snapshot(START - timedelta(minutes=3))[1]["upcoming"]
        assert service.snapshot(START)[0].closed_arcs == expected
        service.accept_refresh(({**watch, "checked_at": END, "status": "UNAVAILABLE"},))
        assert service.snapshot(END)[0].closed_arcs == expected
        receipt, = service.snapshot(END)[1]["events"]
        assert receipt["phase"] == "stale_pending_release"
        changed = END + timedelta(seconds=1)
        service.accept_refresh(({**watch, "checked_at": changed, "status": "FETCHED",
                                 "hash": "changed", "claims": []},))
        assert service.snapshot(changed)[0].closed_arcs == expected
        checked = END + timedelta(seconds=2)
        service.accept_refresh(({**watch, "checked_at": checked, "status": "FETCHED",
                                 "hash": row["source_sha256"], "claims": []},))
        assert not service.snapshot(checked)[0].closed_arcs
        restarted = LiveNavigation(**configured)
        stack.callback(restarted.notice_state.close)
        assert not restarted.snapshot(checked)[0].closed_arcs
        return {"input": "controlled source clock and receipts, no live field evidence",
                "failed_check": "hold", "changed_body": "hold", "post_end_matching_body": "end scheduled mask",
                "restart_after_matching_body": "scheduled mask remains ended"}


def malformed_controls(path, ledger, graph):
    change = {
        "graph_changed": lambda value: value.update(graph_version="different"),
        "bad_hash": lambda value: value["closures"][0].update(source_sha256="bad"),
        "motor_only": lambda value: value["closures"][0].update(mode="motor"),
        "not_bounded": lambda value: value["closures"][0].update(certainty="ambiguous"),
        "unverified_quote": lambda value: value["closures"][0].update(source_excerpt="this text does not exist"),
        "out_of_graph": lambda value: value["closures"][0]["arcs"][0].update(id=len(graph.arcs)),
        "wrong_direction": lambda value: value["closures"][0]["arcs"].pop(),
        "wrong_endpoint": lambda value: value["closures"][0]["arcs"][0].update(to=99999),
        "unbounded_end": lambda value: value["closures"][0].update(end=""),
        "expired_on_review": lambda value: value.update(provenance="reviewed_official_schedule"),
    }
    controls = [("public_historical", path, False)]
    try:
        control_path = path.with_name("_negative_control.json")
        report = {}
        for label, item, replay in controls + [(key, control_path, key != "expired_on_review") for key in change]:
            if label in change:
                modified = deepcopy(ledger)
                change[label](modified)
                item.write_text(json.dumps(modified), encoding="utf-8")
            try:
                load_reviewed_footway(item, graph, replay=replay)
            except ValueError as error:
                report[label] = str(error)
            else:
                raise AssertionError(f"Invalid data accepted: {label}")
        return report
    finally:
        control_path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jfk", type=Path)
    arguments = parser.parse_args()
    arguments.output.mkdir(parents=True, exist_ok=True)
    result = trial(arguments.crosswalk, arguments.campus, arguments.output, arguments.jfk)
    (arguments.output / "paired_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    with (arguments.output / "paired_summary.csv").open("w", encoding="utf-8", newline="") as summary:
        writer = csv.writer(summary)
        writer.writerow(("window", "origin", "datetime", "closed_directed_edges", "predeparture_avoidance",
                         "automatic_meters", "reviewed_meters", "door"))
        for case in result["cases"]:
            writer.writerow((case["window"], case["origin"], case["time"], len(case["expected_closed"]),
                             case["departure_avoidance"], case["automatic"]["distance_m"],
                             case["reviewed"]["distance_m"], case["door"]))
    print(f"{len(result['cases'])} paired routes and {len(result['rejections'])} input refusals")
