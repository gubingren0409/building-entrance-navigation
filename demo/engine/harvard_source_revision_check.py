"""Compare polling-triggered replans using the same controlled official-feed frames."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

from harvard_live import LiveNavigation
from harvard_notices import Claim, NY


def comparison(campus):
    live = LiveNavigation(campus_sources=campus)
    begin = datetime(2026, 12, 25, 12, tzinfo=NY)
    source = "https://www.cambridgema.gov/departments/publicworks/news/controlled-morgan-feed"
    x, y = live.nav.graph.positions[7924465565]
    request = {"x": x, "y": y, "building": "morgan_gate", "identity": "visitor", "step_free": True}
    attempts = {"raw_frame": 0, "source_fields": 0}
    retained = {}
    revisions = {}
    frames = []

    def outcome(result):
        return result["status"], result.get("distance_m"), result.get("route"), result.get("gate_legs")

    for tick in range(24):
        now = begin + timedelta(seconds=10 * tick)
        start = begin + timedelta(seconds=120 * (tick // 12))
        frame = Claim("morgan_gate:gate", "CLOSE", "morgan_gate", "gate", "foot", "announced",
                      start, start + timedelta(seconds=60), "minute", "Maintenance",
                      None, (), source, now, None, 11 + tick, 45 + tick)
        live.accept_refresh(({"id": "controlled", "url": source, "status": "FETCHED",
                              "checked_at": now, "claims": [frame]},))
        state, status = live.snapshot(now)
        signatures = {
            "raw_frame": json.dumps((status["schedule"], status["events"], sorted(state.closed_buildings),
                                     state.uncertain, status["upcoming"], status["pending_gates"],
                                     status["yard_access"]), sort_keys=True),
            "source_fields": status["revision"],
        }
        expected = live.plan_yard_gate(request, state, status, now)
        changed = {}
        for method, signature in signatures.items():
            changed[method] = revisions.get(method) != signature
            if changed[method]:
                retained[method] = live.plan_yard_gate(request, state, status, now)
                revisions[method] = signature
                attempts[method] += 1
            assert outcome(retained[method]) == outcome(expected), (tick, method)
        frames.append({"checked_at": now.isoformat(), "status": expected["status"],
                       "distance_m": expected.get("distance_m"), "triggered": changed})
    return {"method": "Matched source frames with a fresh route query for every observation.",
            "evidence": "Controlled timestamps and notices, published winter policy and surveyed map geometry.",
            "request": request, "attempts_including_initial_route": attempts, "frames": frames}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = comparison(args.campus)
    args.output.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(data["attempts_including_initial_route"])
