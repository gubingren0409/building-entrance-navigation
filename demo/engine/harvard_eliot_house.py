"""Reviewed permit scope for the Eliot House side of John F. Kennedy Street."""

WALKWAY = "jfk-eliot-house"
PERMIT_ID = "1169463"
PERMIT_DESCRIPTION = "jfk st side in between memorial drive and eliot st"
SIDEWALK_WAY = 843886549
TERMINALS = (7629147515, 7628877404)
HARVARD_PROJECT = "https://transportation.harvard.edu/news/2025/06/parking-impacts-during-eliot-house-renewal-project"


def matches_eliot_house_permit(row, address):
    description = row.get("location_description")
    return (row["id"] == PERMIT_ID and address.casefold() == "101 dunster st"
            and row["obstruction_type"] == "Closure" and row.get("obstruction_length_ft") == "400"
            and isinstance(description, str) and " ".join(description.casefold().split()) == PERMIT_DESCRIPTION)


def eliot_house_choice(graph):
    way = graph.ways.get(SIDEWALK_WAY)
    if not way:
        return None
    nodes, tags = way["nodes"], way["tags"]
    if (len(nodes) < 2 or (nodes[0], nodes[-1]) != TERMINALS or tags.get("highway") != "footway"
            or tags.get("footway") != "sidewalk"):
        return None
    segments = tuple(zip(nodes, nodes[1:]))
    expected = {(u, v) for a, b in segments for u, v in ((a, b), (b, a))}
    arcs = graph.by_way.get(SIDEWALK_WAY, ())
    actual = {(graph.arcs[i].start, graph.arcs[i].end) for i in arcs if not graph.arcs[i].restricted}
    if not expected or actual != expected or len(arcs) != len(expected):
        return None
    return {"id": WALKWAY, "permit_id": PERMIT_ID, "label": "JFK Street sidewalk by Eliot House",
            "project_source": HARVARD_PROJECT, "native_arc_ids": sorted(arcs),
            "segments": [[graph.positions[a], graph.positions[b]] for a, b in segments]}
