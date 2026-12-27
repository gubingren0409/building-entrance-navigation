"""Bind MassGIS scene pixels to the outdoor graph without using entrance labels in inference."""
import hashlib
import importlib.util
import math
from pathlib import Path
from collections import Counter
from functools import lru_cache

from pyproj import Transformer
from shapely.geometry import LineString, mapping, Polygon, Point
from common import get
from infer import infer
from map7 import decode, rect, xyfn
from CV_HANDOFF import validate_prediction
from cv import colab_results as cv
from cv.predict import document
from harvard_halls import HALLS, hall_catalog
from harvard_navigation import OFFICIAL_ENTRANCE_LOCATIONS, WIDENER_MAIN
from cv.approach_regions import proposals
from harvard_approach_evidence import candidates, campus_tips

ROOT = Path(__file__).resolve().parents[1] / "guide_scenes"
WAYS = {**{k:v["way"] for k,v in HALLS.items()}, "widener":29725638, "houghton":29633581}
VIEWS = {key: view for key, view in get(ROOT/"index.json").items() if key in WAYS}
SPEC = importlib.util.spec_from_file_location("CV_HANDOFF.halls", validate_prediction.__file__)
contract = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(contract)
contract.massgis = VIEWS
TO_MAP = Transformer.from_crs(6348, 26919, always_xy=True).transform


def image_bytes(key):
    info = VIEWS[key]
    data = (ROOT/(info["image_id"]+".png")).read_bytes()
    if (info["building"] != "way/"+str(WAYS[key]) or info["crs"]!="EPSG:6348"
            or hashlib.sha256(data).hexdigest()!=info["png_sha256"]):
        raise ValueError("IMAGE_BINDING")
    return data


@lru_cache(maxsize=12)
def geometry(graph, key):
    bid = VIEWS[key]["building"]
    building = graph.polygon(WAYS[key])
    objects = {bid:dict(kind="building", geometry=mapping(building))}
    area = building.buffer(90)
    for index, (shapes, tree, kind) in enumerate([
        (graph.obstacles, graph.obstacle_index, "building"),
        (graph.boundaries, graph.boundary_index, "barrier")]):
        for i in tree.query(area):
            other = shapes[i]
            if not other.equals(building):
                objects[kind+str(i)] = dict(kind=kind, geometry=mapping(other))
    degrees = Counter(n for edge in graph.physical for n in edge)
    ways = {graph.arcs[i].way for i in graph.index.query(area)}
    for way in sorted(ways):
        data = graph.ways[way]
        ids = data["nodes"]
        tags = data.get("tags", {})
        if tags.get("highway") not in {"footway","steps","pedestrian","path"}:
            continue
        ends = []
        for n,adj in ((ids[0],ids[1]),(ids[-1],ids[-2])):
            incoming = [graph.arcs[a] for a in graph.by_way[way]
                        if graph.arcs[a].start==adj and graph.arcs[a].end==n]
            ends.append(dict(degree=degrees[n], safe=bool(incoming),
                             restricted=not any(not arc.restricted for arc in incoming)))
        line = LineString([graph.positions[n] for n in ids])
        objects["way/"+str(way)] = dict(kind="walk", geometry=mapping(line), tags=tags, ends=ends)
    return dict(sample_id=key, building_id=bid, objects=objects)


def predictions(key, method, box):
    info = VIEWS[key]
    image_bytes(key)
    if method=="manual":
        doc = document(info, "manual", [(box, 1.0)])
        doc["predictions"][0]["confidence"] = None
        return doc
    if method=="saved":
        doc = get(ROOT/"saved25"/(key+".json"))
        raw = get(ROOT/"saved25"/(key+".raw.json"))
    elif method in ("live","explore"):
        from library import detect
        doc, raw = detect(.25 if method=="live" else .10, key)
    else:
        raise ValueError("METHOD")
    digest, size = cv.MODELS["final"]
    rows = raw["xyxy_conf_cls"]
    conf = .10 if method=="explore" else .25
    if (raw["image"]!=info or raw["weights_sha256"]!=digest
            or raw["params"]!=dict(imgsz=size,conf=conf,iou=.5,max_det=64,verbose=False)
            or raw["status"]!=("OK" if rows else "NO_PREDICTION")
            or any(len(r)!=6 or r[5]!=0 or r[4]<conf for r in rows)
            or doc!=document(info,"YOLO11n-"+digest[:12],[(r[:4],r[4]) for r in rows])):
        raise ValueError("MODEL_BINDING")
    return doc


def inspect_hall(graph, key, method, box=None, survey=None):
    info = VIEWS[key]
    rows = contract.validate(predictions(key,method,box),key,decode)
    scene = geometry(graph,key)
    rules = get(Path(__file__).with_name("masked")/"rules.json")
    project,inverse = xyfn(info["gdal_geo_transform"])
    boxes, matches = [], []
    if key in HALLS:
        registered = hall_catalog(graph)[key]["doors"]
    elif key=="widener":
        registered = [dict(node=WIDENER_MAIN, point=graph.positions[WIDENER_MAIN])]
    else:
        door = OFFICIAL_ENTRANCE_LOCATIONS[key]
        registered = [dict(node=door["map_object"], point=door["point"])]
    regions = []
    for row in rows:
        poly = Polygon([TO_MAP(*project(*p)) for p in rect(row["decoded"]["original"])])
        regions.append((poly,dict(box=row["raw"]["values"],confidence=row["raw"]["confidence"],
                                  detector="manual" if method=="manual" else "yolo")))
    if method in ("saved","live"):
        # No registered doors or graph vertices enter proposal generation.
        detected = proposals(ROOT/(info["image_id"]+".png"),info,graph.polygon(WAYS[key]))
        for candidate in detected:
            points=[inverse(*pt) for pt in candidate["polygon"]]
            bounds=list(Polygon(points).bounds)
            regions.append((Polygon(candidate["polygon"]),dict(box=bounds,confidence=None,
                          quad=points,contrast=candidate["score"],center=candidate["center"],detector="approach")))
    for index,(poly,entry) in enumerate(regions):
        covered=[d for d in registered if poly.covers(Point(d["point"]))]
        if len(covered)!=1:
            boxes.append(dict(entry,status="AMBIGUOUS" if covered else "NO_DOOR",matched=None))
            continue
        if entry["detector"]=="approach":
            # The strip may be broad. Reject off-centre overlaps beyond eight source pixels.
            entry["center_gap_m"]=math.dist(entry["center"],covered[0]["point"])
            if entry["center_gap_m"]>1.2:
                boxes.append(dict(entry,status="OFF_CENTER",matched=None))
                continue
        q = dict(sample_id=key,building_id=info["building"],source="EXTERNAL_UNVERIFIED",
                 prediction_id=f"region-{index}",geometry_type="Polygon",geometry=mapping(poly),
                 purpose="APPROACH_OUTSIDE",crs="EPSG:26919")
        result = infer(scene,q,rules,["M1"])[0]
        # Top-level conflicts include *other* path ends discarded by M1.
        # Only a unique supported candidate with a clear approach can match.
        option = result["options"][0] if result["coordinate"] else None
        point = option["xy"] if option and not option["conflicts"] else None
        d=covered[0]
        node=d["node"] if point and math.dist(point,d["point"])<1e-7 else None
        if key=="houghton" and survey and result["status"]=="REGION_ONLY":
            # This school-surveyed doorway has no OSM graph endpoint.
            terminal=survey.door_nodes.get(d["node"])
            if (terminal in survey.graph.vertices and poly.intersects(graph.polygon(WAYS[key]).exterior)
                    and math.dist(survey.graph.positions[terminal], d["point"])<.01
                    and any(not a.restricted and a.end==terminal for a in survey.graph.arcs)):
                node=d["node"]
                result["status"]="SURVEY_ENDPOINT"
        if node and node not in matches:
            matches.append(node)
        boxes.append(dict(entry,status=result["status"],matched=node))
    only = matches[0] if len(matches)==1 else None
    target=next((d["point"] for d in registered if d["node"]==only),None)
    evidence = []
    if method in ("saved", "live"):
        known = list(registered)
        if key == "widener" and survey:
            south = OFFICIAL_ENTRANCE_LOCATIONS["widener"]
            node = south["map_object"]
            # The official point is on the facade. Use only the existing audited
            # outdoor terminal, never draw a new segment across the setback.
            terminal = survey.door_target(node, allow_approach=True)
            if (terminal in survey.graph.vertices and
                    math.dist(survey.graph.positions[terminal], south["point"]) <= 3 and
                    any(not a.restricted and a.end == terminal for a in survey.graph.arcs)):
                known.append(dict(node=node, point=south["point"]))
        evidence = candidates(graph, WAYS[key], regions, known)
        if key == "widener" and survey:
            for item in evidence:
                if item["source"] == "campus" and item["nearby_node"] == node:
                    incoming = next((arc for arc in survey.graph.arcs
                                     if arc.end == terminal and not arc.restricted
                                     and arc.way == item["object_id"]), None)
                    if incoming is None:
                        item["nearby_node"] = None
                    else:
                        item["path"] = [survey.graph.positions[incoming.start],
                                        survey.graph.positions[terminal]]
    return dict(boxes=boxes,method=method,target=target,
                approach_candidates=evidence, campus_geometry=campus_tips() is not None,
                matched=only,matches=matches,preferred=only if method!="explore" else None,
                comparison={},binding=info["image_id"])


@lru_cache(maxsize=12)
def saved_match(graph, survey, key):
    return inspect_hall(graph,key,"saved",survey=survey)


def available(graph, survey):
    halls=hall_catalog(graph)
    results={k:saved_match(graph,survey,k)["matches"] for k in VIEWS if k not in HALLS or k in halls}
    return {k:nodes for k,nodes in results.items() if nodes}
