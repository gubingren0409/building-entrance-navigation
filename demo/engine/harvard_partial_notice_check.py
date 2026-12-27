"""Reproduce two same-source notice updates across a running app and restart."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from harvard_live import LiveNavigation, locally_applicable_claims
from harvard_notices import NY


SOURCE = "https://accessibility.harvard.edu/campus-access"
INITIAL = datetime(2026, 12, 25, 12, 10, tzinfo=NY)
A = "Solomon Gate will close on December 25, 2026 from 12 p.m. to 1 p.m. for maintenance."
B = "Morgan Gate will close on December 25, 2026 from 12:15 p.m. to 2 p.m. for maintenance."


def batch(text, checked):
    claims = locally_applicable_claims(text, SOURCE, checked)
    return {"id": "E05", "url": SOURCE, "status": "FETCHED", "checked_at": checked,
            "hash": sha256(text.encode()).hexdigest(), "claims": claims}


def measure(campus, crosswalk, jfk, scratch):
    store = scratch / "notice.sqlite3"
    options = {"campus_sources": campus, "crosswalk_network": crosswalk,
               "jfk_network": jfk, "notice_state_path": store}
    app = LiveNavigation(**options)
    x, y = app.nav.graph.positions[7628615195]
    first, second = batch(A, INITIAL), batch(B, INITIAL+timedelta(minutes=10))
    assert [c.target for c in first["claims"]] == ["solomon_gate"]
    assert [c.target for c in second["claims"]] == ["morgan_gate"]

    def snapshot(engine, when):
        _, status = engine.snapshot(when)
        routes = {gate: engine.plan({"x": x, "y": y, "building": gate, "identity": "visitor"}, now=when)
                  for gate in ("morgan_gate", "solomon_gate")}
        return {"time": when.isoformat(), "targets": {c["target"]: c for c in status["events"]},
                "sources": status["sources"], "routes": {name: result["status"] for name, result in routes.items()},
                "route_distances_m": {name: result.get("distance_m") for name, result in routes.items()}}

    app.accept_refresh((first,))
    initial = snapshot(app, INITIAL)
    app.accept_refresh((second,))
    change = snapshot(app, second["checked_at"])
    app.notice_state.close()
    restarted = LiveNavigation(**options)
    restart = snapshot(restarted, second["checked_at"]+timedelta(seconds=1))
    lost_at = second["checked_at"] + timedelta(minutes=55)
    restarted.accept_refresh(({"id": "E05", "url": SOURCE, "status": "UNAVAILABLE", "checked_at": lost_at,
                                "error": "Controlled source outage"},
                               {"id": "D01", "url": "https://libcal.library.harvard.edu/hours/", "status": "FETCHED",
                                "checked_at": lost_at, "claims": [], "calendar": (lost_at.date(), {})}))
    outage = snapshot(restarted, lost_at)
    restarted.notice_state.close()
    return {"conditions": "Controlled publisher-shaped gate claims and clock; official reviewed winter schedule and mapped routes",
            "source_key": SOURCE, "first_text": A, "later_text": B,
            "initial": initial, "after_replacement": change, "after_restart": restart, "after_503": outage}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("crosswalk", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="notice_state_", dir=args.output.parent) as directory:
        result = measure(args.campus, args.crosswalk, args.jfk, Path(directory))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(*(result[key]["routes"] for key in ("initial", "after_replacement", "after_restart", "after_503")))
