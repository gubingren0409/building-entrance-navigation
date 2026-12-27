"""Add reviewed, contiguous OSM segments for the Brattle Street crossings."""
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
import argparse
import json
import math
import re

from harvard_graph import CambridgeGraph, DEMO, DENIED, PROJECT


BRATTLE_CROSSINGS = frozenset({816847830, 945154756})
DISCOVERED_BRATTLE = "brattle_super_crosswalk_pair"
DPW_NEWS_ARTICLE = re.compile(r"/departments/publicworks/news/\d{4}/(?:0[1-9]|1[0-2])/[a-z0-9][a-z0-9-]*")
CROSSWALK_SOURCE_URLS = {
    "E06": "https://www.cambridgema.gov/departments/publicworks/news/2026/09/harvardsquaresupercrosswalkimprovements",
    "KIOSK_PROJECT": "https://www.cambridgema.gov/departments/publicworks/cityprojects/2021/harvardsquarekioskandplaza",
}
SOURCE_PATHS = frozenset(urlsplit(url).path for url in CROSSWALK_SOURCE_URLS.values())
REVIEWED_PATHS = (
    (816789336, 7628615012, 7628612167),
    (816847830, 7628615012, 7629147387),
    (945154756, 7628615011, 8750149712),
    (846351990, 7629147381, 7628877225),
    (817122396, 6298024784, 7629147381),
    (846351989, 7628612167, 7628615009),
    (945154758, 7628615009, 7896230950),
    (816847833, 7896230950, 7628877225),
)


def dpw_news_article(source):
    url = urlsplit(source)
    return (url.scheme == "https" and url.netloc == "www.cambridgema.gov" and not url.query and not url.fragment
            and source == f"https://www.cambridgema.gov{url.path}" and bool(DPW_NEWS_ARTICLE.fullmatch(url.path)))


def brattle_scope(source, target, scope, mode, action):
    if (scope, mode, action) != ("crosswalk", "foot", "CLOSE"):
        return False
    if target == DISCOVERED_BRATTLE:
        return dpw_news_article(source)
    url = urlsplit(source)
    return (target == "crosswalks" and url.scheme == "https" and url.hostname == "www.cambridgema.gov"
            and url.path.rstrip("/") in SOURCE_PATHS)


def path_slice(way, first, last):
    chain = way["nodes"]
    if chain.count(first) != 1 or chain.count(last) != 1:
        raise ValueError(f"Reviewed endpoints changed for way {way['id']}")
    left, right = sorted((chain.index(first), chain.index(last)))
    return chain[left:right + 1]


def permits_reviewed_walking(tags):
    return (tags.get("highway") == "footway" and tags.get("footway") in {"crossing", "sidewalk"}
            and tags.get("foot", tags.get("access")) not in DENIED
            and tags.get("oneway:foot", tags.get("oneway", "no")) == "no"
            and not any(tags.get(key) for key in ("foot:conditional", "access:conditional", "indoor", "conveying"))
            and tags.get("layer", "0") == "0" and tags.get("tunnel", "no") == "no")


def clip_reviewed_osm(raw):
    """Materialize only the reviewed paths and nearby mapped impediments."""
    source = json.loads(raw)
    ways = {item["id"]: item for item in source["elements"] if item["type"] == "way"}
    nodes = {item["id"]: item for item in source["elements"] if item["type"] == "node"}
    selected = []
    for key, first, last in REVIEWED_PATHS:
        way = ways[key]
        if not permits_reviewed_walking(way.get("tags", {})):
            raise ValueError(f"Reviewed walking tags changed for {key}")
        selected.append({**way, "nodes": path_slice(way, first, last)})
    envelope = source["bounds"]
    surface = [
        way for way in ways.values() if
        (way.get("tags", {}).get("building") or way.get("tags", {}).get("barrier") in {"wall", "fence", "hedge"})
        and any(envelope["minlon"] <= nodes[n]["lon"] <= -71.1187
                and 42.3732 <= nodes[n]["lat"] <= 42.37385 for n in way["nodes"])
    ]
    node_ids = {node for way in (*selected, *surface) for node in way["nodes"]}
    return {
        "source_sha256": sha256(raw).hexdigest(), "license": "ODbL 1.0",
        "walks": selected, "surface": surface, "nodes": [nodes[n] for n in sorted(node_ids)],
    }


def load_reviewed_graph(path):
    patch = json.loads(Path(path).read_bytes())
    osm_bytes = (DEMO / "engine/data/U_osm.json").read_bytes()
    arc_bytes = (DEMO / "lamont/graph.json").read_bytes()
    native_osm, native_arcs = json.loads(osm_bytes), json.loads(arc_bytes)
    original = {(row["type"], row["id"]): row for row in native_osm["elements"]}
    elements = dict(original)
    for row in (*patch["nodes"], *patch["surface"], *patch["walks"]):
        key = (row["type"], row["id"])
        if row["type"] == "node" and key in original:
            previous = original[key]
            if (row["lon"], row["lat"]) != (previous["lon"], previous["lat"]):
                raise ValueError(f"OSM position changed at reviewed node {row['id']}")
        elements.setdefault(key, row)
    occupied = {frozenset((a, b)) for a, b, _ in native_arcs}
    additions = []
    expected = {key: (first, last) for key, first, last in REVIEWED_PATHS}
    if {walk["id"] for walk in patch["walks"]} != set(expected):
        raise ValueError("The reviewed crossing network is incomplete.")
    for walk in patch["walks"]:
        key = walk["id"]
        endpoints = walk["nodes"][0], walk["nodes"][-1]
        if not permits_reviewed_walking(walk["tags"]) or set(endpoints) != set(expected[key]):
            raise ValueError(f"Reviewed path no longer matches way {key}")
        for u, v in zip(walk["nodes"], walk["nodes"][1:]):
            if frozenset((u, v)) in occupied:
                continue
            occupied.add(frozenset((u, v)))
            nodes = [elements[("node", n)] for n in (u, v)]
            tags = [node.get("tags", {}) for node in nodes]
            if any(t.get("barrier") not in {None, "kerb", "bollard"} or t.get("foot:conditional")
                   or t.get("access:conditional") for t in tags):
                raise ValueError(f"Unverified barrier on reviewed way {key}")
            distance = math.dist(*(PROJECT.transform(n["lon"], n["lat"]) for n in nodes))
            data = {"way": key, "weight": distance, "step_free_unverified": True}
            additions.extend(((u, v, data), (v, u, data)))
    graph = CambridgeGraph(components=({**native_osm, "elements": list(elements.values())},
                                       [*native_arcs, *additions]))
    graph.reviewed_native_version = sha256(osm_bytes + arc_bytes).hexdigest()
    graph.reviewed_crosswalk_arcs = frozenset(edge for key in BRATTLE_CROSSINGS for edge in graph.by_way[key])
    graph.reviewed_visual_walks = {walk["id"]: walk["nodes"] for walk in patch["walks"]}
    graph.reviewed_visual_buildings = {way["id"]: way["nodes"] for way in patch["surface"]
                                     if way.get("tags", {}).get("building")}
    return graph


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("osm", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    payload = clip_reviewed_osm(args.osm.read_bytes())
    args.output.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    graph = load_reviewed_graph(args.output)
    print("Mapped crossing arcs", len(graph.reviewed_crosswalk_arcs), "graph arcs", len(graph.arcs))
