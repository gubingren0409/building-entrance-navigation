"""Re-evaluate Harvard notice history without updating current navigation."""
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import argparse
import json

from harvard_navigation import ENTRANCES, Navigation, State, encode_claim
from harvard_notices import Claim, NY, extract


def load_claims(folder):
    claims = {}
    receipt = json.loads((folder / "sources_initial/receipt.json").read_bytes())
    for row in receipt:
        if row["status"] == "FETCHED":
            raw = (folder / "sources_initial" / row["text"]).read_text(encoding="utf8")
            claims[row["id"]] = extract(raw, row["url"], observed_at=datetime.fromisoformat(row["checked_at"]))
    for row in json.loads((folder / "inspected_source_excerpts.json").read_bytes()):
        claims.setdefault(row["id"], extract(row["text"], row["url"]))
    return claims


def local(value):
    return datetime.fromisoformat(value).replace(tzinfo=NY)


def load_archived_claims(folder):
    data = json.loads((folder / "first_chain_latest.json").read_bytes())["detector_output"]
    decoded = {}
    for name, claims in data.items():
        decoded[name] = []
        for claim in claims:
            row = dict(claim)
            row["gates"] = tuple(row["gates"])
            for key in ("start", "end", "observed_at", "published_at"):
                if row[key] is not None:
                    row[key] = datetime.fromisoformat(row[key])
            if row["rain_date"] is not None:
                row["rain_date"] = date.fromisoformat(row["rain_date"])
            decoded[name].append(Claim(**row))
    return decoded


def run(folder, *, archived_claims=False):
    nav = Navigation()
    g = nav.graph
    claims = load_archived_claims(folder) if archived_claims else load_claims(folder)
    celebration = claims["E08"]
    theatre = [x for x in celebration if x.target == "theatre"]
    gate = [x for x in celebration if x.target == "yard"]
    assert any(x.start == local("2026-10-30T18:00") and x.end == local("2026-10-30T18:30") for x in theatre)
    assert any(x.start == local("2026-10-30T14:00") and x.permission == "harvard_id" for x in gate)
    assert any(x.mode == "motor_vehicle" for x in claims.get("E07", ()))
    model_doors = (11038367331, 8723387678)
    around = g.positions[688404542]
    near = g.positions[389962296]
    widener = g.positions[12323256438]
    slots = []

    def test(label, clock, evidence, position, building, prefer=None, assumed=(), boundary=False, adjust=None):
        now = local(clock)
        state = nav.state(evidence, now, historical_boundary=boundary, replay=True)
        if adjust:
            state = adjust(state)
        result = nav.plan(*position, building, "harvard_id", state, preferred=prefer, experimental_doors=assumed)
        slots.append({"case": label, "clock": now.isoformat(), "experimental_boundary": boundary,
                      "state_override": adjust is not None, "arc_count": len(state.closed_arcs),
                      "result": result})
        return result

    clock = "2026-10-30T"
    normal = test("before_event", clock+"17:58", theatre, around, "lamont", model_doors[0], model_doors)
    active = test("during_event", clock+"18:10", theatre, around, "lamont", model_doors[0], model_doors, True)
    restored = test("after_event", clock+"18:30", theatre, around, "lamont", model_doors[0], model_doors, True)
    unaffected_before = test("local_route_before", clock+"17:58", theatre, near, "lamont", model_doors[1], model_doors)
    unaffected_after = test("local_route_during", clock+"18:10", theatre, near, "lamont", model_doors[1], model_doors, True)
    test("candidate_boundary_unknown", clock+"18:10", theatre, around, "lamont", model_doors[0], model_doors)
    test("yard_gate_unresolved", clock+"18:10", gate, around, "lamont", model_doors[0], model_doors)
    test("widener_during", clock+"18:10", theatre, widener, "widener", boundary=True)
    test("historic_widener_renovation", "2003-02-01T12:00", claims.get("E02", []), widener, "widener")
    test("historic_widener_reopening", "2003-04-16T12:00", claims.get("E02", []) + claims.get("E03", []), widener, "widener")
    test("houghton_unknown", clock+"17:58", [], around, "houghton")
    test("controlled_lamont_door_closed", clock+"17:58", [], near, "lamont", model_doors[1], model_doors,
         adjust=lambda st: replace(st, closed_doors=frozenset({model_doors[1]})))
    test("controlled_lamont_building_closed", clock+"17:58", [], near, "lamont", model_doors[1], model_doors,
         adjust=lambda st: replace(st, closed_buildings=frozenset({"lamont"})))
    assert normal["status"] == restored["status"] == "ROUTE"
    assert normal["arc_ids"] == restored["arc_ids"]
    assert active["status"] in {"ROUTE", "NO_LEGAL_ROUTE"}
    assert not set(active.get("arc_ids", ())) & nav.theatre_arcs
    assert unaffected_before["status"] == unaffected_after["status"] == "ROUTE"
    assert unaffected_before["arc_ids"] == unaffected_after["arc_ids"]
    return {"clock_mode": "retrospective snapshot simulation; publication visibility is unknown for some notices",
            "input_mode": "archived detector output" if archived_claims else "original notice text",
            "graph": {"version": g.version, "arcs": len(g.arcs), "nodes": len(g.vertices),
                      "guarded_arcs": sum(a.restricted for a in g.arcs), "theatre_arcs": len(nav.theatre_arcs)},
            "detector_output": {key: list(map(encode_claim, rows)) for key, rows in claims.items()},
            "slots": slots}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archived-claims",action="store_true",
                        help="Recalculate routes from archived detector output when original texts are unavailable")
    args = parser.parse_args()
    result = run(args.evidence_folder,archived_claims=args.archived_claims)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    for row in result["slots"]:
        outcome = row["result"]
        print(row["case"], outcome["status"], round(outcome.get("distance_m", 0), 2),
              outcome.get("door", {}).get("node"))
