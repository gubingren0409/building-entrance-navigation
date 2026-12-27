"""Replay named Yard gate restrictions against identical maps and query points."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from time import perf_counter_ns

from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_notices import NY


DAY = datetime(2026, 12, 25, tzinfo=NY)
PUBLISHER = "https://www.hupd.harvard.edu/"
CONTROLLED_GATE_TEXT = {
    name: f"{name} Gate will close on December 25, 2026 from 12:01 p.m. to 1 p.m. for maintenance."
    for name in ("Morgan", "Solomon")
}


def gate_claims(*names):
    return [claim for name in names for claim in locally_applicable_claims(CONTROLLED_GATE_TEXT[name], PUBLISHER, DAY)]


def observe(app, when, claims):
    calendar = {key: [(DAY + timedelta(hours=8), DAY + timedelta(hours=19))]
                for key in ("widener", "lamont", "houghton")}
    app.accept_refresh((
        {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
         "checked_at": when, "claims": [], "calendar": (DAY.date(), calendar)},
        {"id": "controlled_gates", "url": PUBLISHER, "status": "FETCHED", "checked_at": when,
         "title": "Controlled gate input for replay", "claims": claims},
    ))


def run(campus, crosswalk, jfk, connector, repeats):
    app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk,
                         yard_connector=connector)
    start_time = DAY + timedelta(hours=12)
    start_node = 7631495429
    points = {building: app.nav.graph.positions[start_node] for building in ("widener", "lamont", "houghton")}
    morgan = gate_claims("Morgan")
    solomon = gate_claims("Solomon")
    assert len(morgan) == len(solomon) == 1 and all(c.start == start_time + timedelta(minutes=1) for c in morgan + solomon)
    results = {}

    def query(label, building, when, notices, *, preferred=None, step_free=False, identity="harvard_id", point=None):
        x, y = point if point is not None else points[building]
        request = {"x": x, "y": y, "building": building, "identity": identity, "step_free": step_free,
                   "preferred_door": preferred}
        observe(app, when, notices)
        route = app.plan(request, now=when)
        samples = []
        for _ in range(repeats):
            t = perf_counter_ns()
            json.dumps(app.plan(request, now=when), allow_nan=False)
            samples.append((perf_counter_ns() - t) / 1e6)
        results[label] = {"input": request, "time": when.isoformat(), "result": route, "warm_latency_ms": samples}
        return route.get("door", {}).get("node")

    # Each building has an independent received-source sequence.
    for building, affected in (("widener", morgan), ("lamont", solomon), ("houghton", solomon)):
        app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk,
                             yard_connector=connector)
        earlier = start_time - timedelta(minutes=15)
        identity = "visitor" if building == "houghton" else "harvard_id"
        door = query(f"{building}_normal", building, earlier, affected, identity=identity)
        query(f"{building}_future", building, start_time, affected, preferred=door, identity=identity)
        active = start_time + timedelta(minutes=2)
        query(f"{building}_one_gate_closed", building, active, affected, preferred=door, identity=identity)
        query(f"{building}_step_free", building, active, affected, preferred=door, step_free=True, identity=identity)
        query(f"{building}_both_gates_closed", building, active + timedelta(minutes=1), morgan + solomon,
              preferred=door, identity=identity)
        query(f"{building}_after_end", building, start_time + timedelta(minutes=65), morgan + solomon,
              preferred=door, identity=identity)

    # A vehicle-only restriction must leave the pedestrian route unchanged.
    app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk,
                         yard_connector=connector)
    motor, = locally_applicable_claims(
        "Morgan Gate will close to vehicles on December 25, 2026 from 12:01 p.m. to 1 p.m. for maintenance.",
        PUBLISHER, DAY)
    assert motor.mode == "motor_vehicle"
    active = start_time + timedelta(minutes=2)
    query("widener_vehicle_only", "widener", active, [motor])
    query("widener_visitor_refusal", "widener", active, morgan, identity="visitor")
    for name, building, affected, door in (("Morgan Gate", "widener", morgan, 1727),
                                           ("Solomon Gate", "houghton", solomon, 1736)):
        app = LiveNavigation(campus_sources=campus, crosswalk_network=crosswalk, jfk_network=jfk,
                             yard_connector=connector)
        junction = app.surveyed.street_junctions[name]
        point = app.surveyed.graph.positions[junction.campus_node]
        query(f"{building}_at_street_seam_before_close", building, affected[0].start - timedelta(seconds=1),
              affected, preferred=door, point=point)
    return {"conditions": "Actual Harvard and Cambridge geometry; observed winter policy; controlled gate notices, clock and library hours",
            "gate_notice_text": CONTROLLED_GATE_TEXT, "start_node": start_node,
            "reviewed_link_loaded": connector is not None, "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("campus", "crosswalk", "jfk", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--connector", type=Path)
    parser.add_argument("--repeats", type=int, default=0)
    args = parser.parse_args()
    result = run(args.campus, args.crosswalk, args.jfk, args.connector, args.repeats)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print({label: (row["result"]["status"], row["result"].get("gate_names"), row["result"].get("distance_m"))
           for label, row in result["cases"].items()})
