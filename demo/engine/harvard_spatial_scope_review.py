"""Audit address and route-scope transfer without inventing a closed length."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import argparse
import json

from harvard_navigation import Navigation
from harvard_notices import Claim, NY


WADSWORTH_ID = 29684617
ADDRESS_SOURCE = "https://guides.library.harvard.edu/hua/wadsworthhouse"


def review(folder):
    input_doc=json.loads((folder/"second_confirmation_sealed/source_units.json").read_bytes())
    inputs={r["id"]:r for r in input_doc["documents"]}
    output=json.loads((folder/"second_confirmation_v3/posthoc_receipt.json").read_bytes())
    estimate={r["id"]:r["output"] for r in output}
    nav=Navigation()
    graph=nav.graph
    house=graph.ways[WADSWORTH_ID]
    tags=house["tags"]
    assert (tags["addr:housenumber"],tags["addr:street"])==("1341","Massachusetts Avenue")
    footprint=graph.polygon(WADSWORTH_ID)
    by_way=defaultdict(list)
    for arc, line in zip(graph.arcs,graph.segments):
        highway=graph.ways[arc.way].get("tags",{}).get("highway")
        if highway in {"footway","path","pedestrian","steps"} and footprint.distance(line)<=30:
            by_way[arc.way].append((arc.id,footprint.distance(line)))
    nearby=[
        {"osm_way":key,"candidate_arc_ids":[id for id,_ in sorted(rows)],
         "distance_from_footprint_m":round(min(d for _,d in rows),4)}
        for key,rows in by_way.items()
    ]
    geocoded=next(item for item in estimate["S02"] if item["temporal_diagnostics"]["location_anchor"]
                  =="1341 Massachusetts Avenue")
    start=datetime.fromisoformat(geocoded["start"]).replace(tzinfo=NY)
    end=datetime.fromisoformat(geocoded["end"]).replace(tzinfo=NY)
    point_test=Claim(key="massachusetts_avenue:frontage_1341",action="CLOSE",target="massachusetts_avenue",
                     scope="sidewalk",mode="foot",phase="reported",start=start,end=end,precision="day",
                     reason="Wadsworth project",permission="public_access_prohibited",gates=(),
                     source=inputs["S02"]["url"],observed_at=None,published_at=None,
                     evidence_start=geocoded["evidence_start"],evidence_end=geocoded["evidence_end"])
    historical=datetime(2024,7,30,12,tzinfo=NY)
    state=nav.state([point_test],historical,replay=True)
    assert state.events and not state.closed_arcs and not state.closed_buildings
    return {
        "S02":{"document":inputs["S02"]["url"],"address_independent_source":ADDRESS_SOURCE,
               "osm_reference":f"https://www.openstreetmap.org/way/{WADSWORTH_ID}",
               "address":{"building":tags["name"],"number":tags["addr:housenumber"],"street":tags["addr:street"]},
               "time_evidence":{"closed_days":[geocoded["start"],geocoded["temporal_diagnostics"]["last_listed_closed_day"]],
                                "exclusive_calendar_boundary":geocoded["end"],
                                "snapshot":historical.isoformat()},
               "candidate_only_sensitivity":{"within_15_m":sum(r["distance_from_footprint_m"]<=15 for r in nearby),
                                             "within_30_m":len(nearby)},
               "candidate_ways":sorted(nearby,key=lambda r:r["distance_from_footprint_m"]),
               "accepted_closure_arcs":list(state.closed_arcs),"uncertainty":state.uncertain,
               "scope":"Address confirmed. The side and street limits remain unspecified, and the graph postdates the event."},
        "S01":{"document":inputs["S01"]["url"],"accepted_pedestrian_closure_arcs":[],
               "scope":"The notice expressly retains pedestrian crosswalk access; a vehicle detour is not a walking closure."},
        "S05":{"document":inputs["S05"]["url"],"accepted_pedestrian_closure_arcs":[],
               "scope":"The source describes a vehicle restriction, not a verified change in pedestrian rights."},
        "native_graph":graph.version,
    }


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    doc=review(args.evidence)
    args.output.write_text(json.dumps(doc,indent=2,ensure_ascii=False),encoding="utf8")
    print(doc["S02"]["candidate_only_sensitivity"],doc["S02"]["accepted_closure_arcs"])
