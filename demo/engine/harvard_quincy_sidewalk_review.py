"""Review Quincy construction ownership and test side-specific masks on a static map."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree

import fitz
import networkx as nx
from shapely.geometry import LineString

from harvard_city_minutes_modern import run_document
from harvard_graph import CambridgeGraph, PROJECT, Start
from harvard_notices import first_date
from harvard_sources import PageText


CORRIDOR = re.compile(r"\bQuincy St\s*\(\s*Cambridge St\s*[-–]\s*Kirkland St\s*\)", re.I)
STAGING = re.compile(
    r"\bStage granite curb for resetting next week\.\s+"
    r"Close sidewalk to pedestrians while curb is staged and installed\.", re.I,
)
RESTORATION = re.compile(
    r"^Eversource has completed their obligations on the corridor\. This includes restoring the sidewalk "
    r"on the west side of the road and repaving the northbound travel lane\.$", re.I,
)
BBOX = (-71.1177, 42.3750, -71.1118, 42.3792)
NORTH_WEST, SOUTH_WEST = 7631495218, 7631495239
WEST_SIDE, EAST_SIDE = 817122357, 817122362


def normalize(value):
    return " ".join((value or "").split())


def restriction_row(row):
    cells = [normalize(cell) for cell in row]
    owner = next((cell for cell in cells if re.match(r"^EVERSOURCE PAVING\b", cell)), None)
    for cell in cells:
        if owner and CORRIDOR.search(cell) and STAGING.search(cell):
            return True
    return False


def extract_closure(pdf):
    output = []
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        meeting = first_date(doc[0].get_text())
        for index, page in enumerate(doc, 1):
            text = normalize(page.get_text())
            if "EVERSOURCE PAVING" not in text or not (CORRIDOR.search(text) and STAGING.search(text)):
                continue
            for table in page.find_tables().tables:
                for row in table.extract():
                    if restriction_row(row):
                        output.append({
                            "meeting_local_date": meeting.isoformat() if meeting else None,
                            "page": index, "owner": "Eversource Paving", "action": "CLOSE", "mode": "foot",
                            "corridor": ["Cambridge Street", "Quincy Street", "Kirkland Street"],
                            "work_phase": "granite curb staging and installation",
                            "timing_evidence": "during staging and installation; no explicit interval",
                            "closure_side": None, "effective_start": None, "effective_end": None,
                            "eligible_for_live_mask": False,
                        })
    return output


def extract_restoration(html):
    parser = PageText()
    parser.feed(html.decode("utf-8"))
    parser.close()
    lines = parser.text().splitlines()
    matched = [index for index, line in enumerate(lines)
               if line == "August 2026 Update: Implementation Coming Soon"]
    if (len(matched) != 1 or matched[0] + 1 >= len(lines)
            or not RESTORATION.fullmatch(lines[matched[0] + 1])):
        raise ValueError("The project's dated restoration section needs review.")
    return {"statement": "publisher reports west sidewalk construction restoration completed",
            "report_month": "2026-08", "restored_side": "west", "opening_time": None,
            "field_pedestrian_passage_observed": False, "exact_edges_cleared": False}


def related_claim(claim):
    content = " ".join(value for key in ("quote", "location", "project")
                       if isinstance(value := claim.get(key), str))
    return bool(CORRIDOR.search(content) or STAGING.search(content))


def check_row_controls():
    location = "Quincy St (Cambridge St - Kirkland St)"
    staging = "Stage granite curb for resetting next week."
    closure = "Close sidewalk to pedestrians while curb is staged and installed."
    cases = {
        "owned_curb_closure": (["EVERSOURCE PAVING", f"{location}. {staging} {closure}"], True),
        "wrong_owner": (["EVERSOURCE ELECTRIC", f"{location}. {staging} {closure}"], False),
        "wrong_limits": (["EVERSOURCE PAVING", f"Quincy St (Harvard St - Broadway). {staging} {closure}"], False),
        "vehicle_lane_only": (["EVERSOURCE PAVING", f"{location}. {staging} Close one vehicle lane."], False),
        "sidewalk_maintained": (["EVERSOURCE PAVING", f"{location}. {staging} Pedestrian access remains open."], False),
        "pavement_only": (["EVERSOURCE PAVING", f"{location}. Milling and paving."], False),
    }
    outputs = {}
    for name, (row, expected) in cases.items():
        result = restriction_row(row)
        assert result == expected, (name, result)
        outputs[name] = {"accepted": result, "expected": expected, "control": True}
    return outputs


def evaluate_documents(evidence, receipts):
    results = {}
    for name, row in receipts.items():
        if not name.startswith("minutes") or row["status"] != "FETCHED":
            continue
        raw = (evidence / name).read_bytes()
        assert sha256(raw).hexdigest() == row["sha256"]
        baseline = run_document(raw)
        output = extract_closure(raw)
        results[name] = {"source": row["url"], "sha256": row["sha256"],
                         "existing_arms": {k: {"total_claims": len(arm["claims"]),
                                               "matching_quincy_entries": sum(map(related_claim, arm["claims"]))}
                                           for k, arm in baseline["arms"].items()},
                         "owned_rows": output}
    positives = {"minutes03302026.pdf", "minutes04062026.pdf"}
    assert {name for name, data in results.items() if data["owned_rows"]} == positives
    assert all(len(results[name]["owned_rows"]) == 1 for name in positives)
    entries = sorted((results[name]["owned_rows"][0] for name in positives), key=lambda row: row["meeting_local_date"])
    paired = {"version_dates": [row["meeting_local_date"] for row in entries],
              "candidate_works": 1, "relative_schedule_repeated": True,
              "continuous_closure_proven": False, "supersession_proven": False,
              "automatic_mask_allowed": False}
    return results, paired


def load_pedestrian_graph(raw):
    root = ElementTree.fromstring(raw)
    nodes = {int(item.get("id")): (float(item.get("lon")), float(item.get("lat")))
             for item in root.iterfind("node")}
    positions = {key: PROJECT.transform(*lonlat) for key, lonlat in nodes.items()}
    allowed_footways = {"sidewalk", "crossing", "traffic_island"}
    denied_foot = {"no", "private", "customers", "delivery", "permit"}
    ways, arcs = [], []
    streets = {"Quincy Street", "Cambridge Street", "Kirkland Street"}
    context = []
    for entry in root.iterfind("way"):
        tags = {tag.get("k"): tag.get("v") for tag in entry.iterfind("tag")}
        ids = [int(child.get("ref")) for child in entry.iterfind("nd")]
        if len(ids) < 2 or not all(node in nodes for node in ids):
            continue
        way = int(entry.get("id"))
        if tags.get("highway") and tags.get("name") in streets:
            context.append({"name": tags["name"], "coordinates": [nodes[node] for node in ids]})
        if not (tags.get("highway") == "footway" and tags.get("footway") in allowed_footways
                and tags.get("access") not in denied_foot and tags.get("foot") not in denied_foot):
            continue
        if (tags.get("footway") == "crossing" and
                (tags.get("crossing") not in {"traffic_signals", "marked", "uncontrolled"}
                 or tags.get("crossing:markings") == "no")):
            continue
        if tags.get("indoor") == "yes" or tags.get("tunnel") == "yes":
            continue
        ways.append({"type": "way", "id": way, "nodes": ids, "tags": tags})
        direction = tags.get("oneway:foot")
        for first, last in zip(ids, ids[1:]):
            meters = LineString([positions[first], positions[last]]).length
            if not meters:
                continue
            record = {"way": way, "weight": meters}
            if direction != "-1":
                arcs.append((first, last, record))
            if direction not in {"yes", "1", "true"}:
                arcs.append((last, first, record))
    used = {node for way in ways for node in way["nodes"]}
    points = [{"type": "node", "id": node, "lon": nodes[node][0], "lat": nodes[node][1]} for node in sorted(used)]
    bounds = dict(zip(("minlon", "minlat", "maxlon", "maxlat"), BBOX, strict=True))
    return CambridgeGraph(components=({"bounds": bounds, "elements": points + ways}, arcs)), context


def check_routes(graph):
    start = Start(graph.positions[NORTH_WEST], NORTH_WEST, (), 0.0)
    cases = {
        "mapped_baseline": (),
        "west_side_controlled_mask": (WEST_SIDE,),
        "east_side_controlled_mask": (EAST_SIDE,),
        "both_sides_controlled_mask": (WEST_SIDE, EAST_SIDE),
        "controlled_mask_removed": (),
    }
    outcomes = {}
    for name, masked_ways in cases.items():
        blocked = frozenset(edge for way in masked_ways for edge in graph.by_way[way])
        route = graph.search(start, {SOUTH_WEST}, blocked, astar=True, step_free=False)
        oracle = nx.MultiDiGraph()
        for arc in graph.arcs:
            if not arc.restricted and arc.id not in blocked:
                oracle.add_edge(arc.start, arc.end, weight=arc.meters)
        if route is None:
            assert not nx.has_path(oracle, NORTH_WEST, SOUTH_WEST)
            outcomes[name] = {"status": "NO_ROUTE", "controlled_ways": masked_ways}
            continue
        answer = nx.dijkstra_path_length(oracle, NORTH_WEST, SOUTH_WEST)
        assert abs(answer - route.meters) < 0.00001
        assert not set(route.edges).intersection(blocked)
        ways = list(dict.fromkeys(graph.arcs[edge].way for edge in route.edges))
        outcomes[name] = {"status": "ROUTE", "controlled_ways": masked_ways, "distance_m": route.meters,
                          "oracle_distance_m": answer, "used_osm_ways": ways, "arc_ids": route.edges,
                          "geometry_utm19": graph.geometry(start, route)}
    before = outcomes["mapped_baseline"]
    assert outcomes["controlled_mask_removed"] == before
    assert WEST_SIDE in before["used_osm_ways"] and EAST_SIDE not in before["used_osm_ways"]
    west = outcomes["west_side_controlled_mask"]
    assert EAST_SIDE in west["used_osm_ways"] and west["distance_m"] > before["distance_m"]
    assert outcomes["east_side_controlled_mask"]["distance_m"] == before["distance_m"]
    return outcomes


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("evidence", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    receipts = {row["file"]: row for row in json.loads((args.evidence / "source_capture.json").read_bytes())}
    results, pairing = evaluate_documents(args.evidence, receipts)
    html = (args.evidence / "project.html").read_bytes()
    osm = (args.evidence / "quincy_osm.xml").read_bytes()
    assert sha256(html).hexdigest() == receipts["project.html"]["sha256"]
    assert sha256(osm).hexdigest() == receipts["quincy_osm.xml"]["sha256"]
    graph, context = load_pedestrian_graph(osm)
    choices = check_routes(graph)
    current = CambridgeGraph()
    assert not current.bind(*graph.positions[NORTH_WEST]) and not current.bind(*graph.positions[SOUTH_WEST])
    payload = {
        "study_scope": "historical contractor warnings and restoration with controlled masks on current geography",
        "meeting_packets": results, "repeated_contractor_row": pairing,
        "row_scope_controls": check_row_controls(),
        "restoration": {**extract_restoration(html), "source": receipts["project.html"]["url"]},
        "static_osm": {"source": receipts["quincy_osm.xml"]["url"], "sha256": receipts["quincy_osm.xml"]["sha256"],
                       "graph_version": graph.version, "pedestrian_arc_count": len(graph.arcs),
                       "counts_by_footway": dict(Counter(way["tags"]["footway"] for way in graph.ways.values())),
                       "endpoint_osm_ids": [NORTH_WEST, SOUTH_WEST], "street_context_lonlat": context,
                       "field_access_verified": False},
        "controlled_routes": choices,
        "default_harvard_graph": {"version": current.version, "bounds": current.bounds,
                                  "same_endpoints_bind_to_current_demo": False},
    }
    with args.output.open("x", encoding="utf-8") as destination:
        json.dump(payload, destination, indent=2, ensure_ascii=False)
        destination.write("\n")
    print("Two separate meeting observations of one candidate work phase; exact live masks admitted: 0.")
    print("Mapped controls:", {key: round(row.get("distance_m", 0), 2) if row["status"] == "ROUTE"
                              else row["status"] for key, row in choices.items()})


if __name__ == "__main__":
    main()
