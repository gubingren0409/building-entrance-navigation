"""Outdoor directions to mapped Harvard Yard doors. No inference of indoor access."""
from datetime import datetime, timedelta
from urllib.parse import quote

from shapely.geometry import Point

from harvard_graph import Start
from harvard_johnston_gate import NODES as JOHNSTON, TARGET as JOHNSTON_TARGET


def entrance(node, label, filename, author, license_name, license_path, source, caption, facade=False):
    return dict(node=node, label=label, photo_url="/walk/entrance-photo/"+filename+".jpg",
                photo_credit=author+" · Wikimedia Commons", photo_license_label=license_name,
                photo_license="https://creativecommons.org/"+license_path+"/",
                photo_source="https://commons.wikimedia.org/wiki/File:"+quote(source.replace(" ", "_"),safe="(),"),
                photo_caption=caption, photo_scope="facade_reference" if facade else "entrance",
                source="https://www.openstreetmap.org/node/"+str(node))


HALLS = {
    "lehman": dict(name="莱曼楼", english="Lehman Hall", way=29633562, doors=[
        dict(node=688404503,label="莱曼楼庭院侧入口",photo_url="/walk/entrance-photo/lehman-facade.jpg",
             source="https://www.openstreetmap.org/node/688404503",
             photo_caption="学生中心朝向庭院的台阶与入口。",photo_scope="facade_reference",
             photo_credit="Harvard Griffin GSAS",photo_license_label="校方来源",
             photo_license="https://gsas.harvard.edu/student-center",
             photo_source="https://gsas.harvard.edu/sites/default/files/styles/large_news_1/public/2023-02/20220511_StuCenterShots_DS_023.jpg?itok=Q1MSKLoL")]),
    "matthews": dict(name="马修斯楼", english="Matthews Hall", way=29824107, doors=[
        entrance(12331020584, "马修斯楼东侧主入口", "matthews-facade", "6SN7", "CC BY 2.0",
                 "licenses/by/2.0", "Matthews Hall, Harvard.jpg", "马修斯楼的砖拱入口，建筑外观参考。",True)]),
    "straus": dict(name="斯特劳斯楼", english="Straus Hall",way=29789621,doors=[
        entrance(688404507, "斯特劳斯楼东门","straus-facade","Daderot","CC0 1.0","publicdomain/zero/1.0",
                 "Straus Hall - Harvard University - DSC09306.JPG","斯特劳斯楼庭院侧立面。",True)]),
    "sever": dict(name="塞弗楼", english="Sever Hall", way=29530656, doors=[
        entrance(12319794862, "塞弗楼东门", "sever-east", "Z3lvs", "CC0 1.0", "publicdomain/zero/1.0",
                 "Sever Hall east entrance bay and carved brick panels, Harvard University, Cambridge, Massachusetts.jpg", "东侧入口，摄于 2023 年。")]),
    "university": dict(name="大学礼堂", english="University Hall", way=29530618, doors=[
        entrance(12300101716, "大学礼堂东侧主入口", "university-east", "Daderot", "CC BY-SA 3.0", "licenses/by-sa/3.0",
                 "University Hall (Harvard University) - east facade.JPG", "大学礼堂东侧外观，摄于 2007 年。", True)]),
    "harvard": dict(name="哈佛大厅", english="Harvard Hall", way=29934296, doors=[
        entrance(12303553749, "哈佛大厅南门", "harvard-south", "Ajay Suresh", "CC BY 4.0", "licenses/by/4.0",
                 "Harvard Hall - Harvard University (54940854016).jpg", "哈佛大厅入口立面，摄于 2025 年。", True)]),
}
HALL_PHOTOS = frozenset(d["photo_url"].split("/")[-1] for hall in HALLS.values() for d in hall["doors"])

TERM_ACCESS = dict(
    label="哈佛文理学院门禁说明",
    url="https://adminops.fas.harvard.edu/sites/g/files/omnuum796/files/2026-03/March%205%20FINAL%20presentation%20handout%20v2.pdf#page=30",
    note="校方曾公布 2026 年春季主入口的门禁安排，适用期已结束。全楼开放时间暂未确认。")
DORM = dict(label="哈佛学院住宿说明",url="https://college.harvard.edu/life-at-harvard/student-stories/first-year-student-housing-explained",
            note="学生宿舍，访客请先联系住户。全楼开放时间暂未确认。")
HOURS_REVIEW = {
    "harvard": TERM_ACCESS, "sever": TERM_ACCESS,
    "university": dict(label="校方办公室时间", url="https://prizes.fas.harvard.edu/contact-us",
                       note="奖项办公室周一至周五 9:00–17:00 办公。全楼开放时间暂未确认。"),
    "matthews": DORM, "straus": DORM,
    "lehman": dict(label="学生中心开放时间",url="https://gsas.harvard.edu/student-center",
                   note="学期内工作日 8:00–22:00，周末 12:00–22:00。暑期工作日 8:00–18:00，周末关闭。2026 年 12 月 24 日至 2027 年 1 月 3 日寒假关闭。"),
}


def hall_catalog(graph):
    result = {}
    for key, hall in HALLS.items():
        way = graph.ways.get(hall["way"], {})
        doors = []
        for door in hall["doors"]:
            node = door["node"]
            tags = graph.nodes.get(node, {}).get("tags", {})
            if (node in way.get("nodes", ()) and node in graph.vertices
                    and tags.get("entrance") in {"main", "secondary", "yes"}
                    and tags.get("access") not in {"private", "no"}):
                doors.append({**door, "point": graph.positions[node]})
        if doors:
            result[key] = {**hall, "doors": doors, "hours_review": HOURS_REVIEW[key]}
    return result


def plan_hall(app, data, state, status, now, speed):
    key = data["building"]
    graph, survey = app.nav.graph, app.surveyed
    status = {**status, "schedule": {**status.get("schedule", {}), key: "UNKNOWN"}}
    base = {"building": key, "source_status": status, "events": status["events"], "hours_unknown": True}
    if key=="lehman" and "2026-12-24" <= now.date().isoformat() < "2027-01-04":
        status["schedule"][key]="SCHEDULED_CLOSED"
        base.update(hours_unknown=False,closed_at_departure=True,exterior_only=True)
    def refuse(code):
        return {**base, "status": code}
    if not survey or survey.yard_area is None:
        return refuse("UNKNOWN_CONNECTION")
    if data.get("identity") not in {"harvard_id", "visitor"} or data.get("step_free"):
        return refuse("ACCESS_DENIED")
    point = float(data["x"]), float(data["y"])
    if app.johnston_gate and app.johnston_gate.recess.covers(Point(point)):
        return refuse("UNKNOWN_START")
    if key in state.closed_buildings or state.unresolved_entrance(key):
        return refuse("ENTRANCE_UNAVAILABLE")
    if state.active_candidate_area and app.nav.theatre.covers(Point(point)):
        return refuse("START_IN_RESTRICTED_AREA")
    all_doors = hall_catalog(graph).get(key, {}).get("doors", ())
    status["entrance_options"] = {**status.get("entrance_options", {}), key: [
        dict(node=d["node"], point=d["point"], status="ENTRANCE_RESTRICTED"
             if d["node"] in state.closed_doors else "UNKNOWN") for d in all_doors]}
    options = [d for d in all_doors if d["node"] not in state.closed_doors
               and data.get("preferred_door") in (None, d["node"])]
    if not options:
        return refuse("ENTRANCE_UNAVAILABLE")
    blocked = state.closed_arcs | survey.native_inside_only
    if state.active_candidate_area:
        blocked |= app.nav.theatre_arcs
    inside = survey.yard_area.contains(Point(point))
    start = graph.bind(*point)
    if start and survey.crosses_yard_boundary(point, start.point):
        start = None
    if inside and not start:
        return refuse("UNKNOWN_START")
    # Reuse the audited gate paths; append only at an exact network vertex or reviewed seam.
    prefix, allowed = None, set()
    if not inside:
        if app.johnston_gate:
            candidate = app.plan_yard_gate({**data, "building": JOHNSTON_TARGET}, state, status, now)
            if candidate["status"] == "ROUTE" and candidate["route"][-1] == graph.positions[JOHNSTON[-1]]:
                prefix = candidate
        yard = status.get("yard_access")
        if yard and yard["public_access_posted"] and not any(e.scope=="yard_entry" for e in state.events):
            for name, target in (("Widener","morgan_gate"), ("Solomon","solomon_gate")):
                if name in yard["entry_gates"] and not app.gate_notices(status, target):
                    allowed.add(name)
    proposals = []
    for door in options:
        if inside or prefix:
            anchor = start if inside else Start(graph.positions[JOHNSTON[-1]], JOHNSTON[-1], (), 0)
            tail = graph.search(anchor, {door["node"]}, blocked, astar=True)
            if tail:
                first = prefix or {}
                line = graph.geometry(anchor, tail)
                proposals.append({**base, "status":"ROUTE", "door":door,
                    "route": first["route"]+line[1:] if prefix else line,
                    "distance_m":first.get("distance_m",0)+tail.meters,
                    "gate_names":["Johnston Gate"] if prefix else [],
                    "gate_legs":first.get("gate_legs",[]), "gate_arc_ids":first.get("gate_arc_ids",[]),
                    "native_arc_ids":(*first.get("native_arc_ids",()), *tail.edges),
                    "revalidate_at":first.get("revalidate_at")})
        if not inside and allowed and app.widener_north_join:
            walk = app.widener_north_candidate(data, point, allowed, state, status, now,
                                               origin=None, exterior_door=door)
            if walk:
                proposals.append({**base, **walk})
    for route in sorted(proposals, key=lambda r:r["distance_m"]):
        if app.check_celebration_entry_scope(data, state, route)["status"] != "ROUTE":
            continue
        if status.get("crosswalk_schedule_reviews") and app.nav.brattle_arcs.intersection(route["native_arc_ids"]):
            continue
        conflict, gate_check = app.gate_window_check(route["gate_legs"],status,now)
        impending, path_check = app.upcoming_route_check(route["route"],status["upcoming"],now,
                                                         native_arcs=route["native_arc_ids"])
        if conflict or impending:
            continue
        arrival = now+timedelta(seconds=route["distance_m"]/speed)
        if any(ev.get("target")==key and ev.get("action") in ("CLOSE","LIMIT_ENTRY","EVACUATE")
               and (not ev.get("start") or datetime.fromisoformat(ev["start"])<=arrival)
               for ev in status.get("upcoming",())):
            continue
        previous = datetime.fromisoformat(route["revalidate_at"]) if route.get("revalidate_at") else None
        checks = [t for t in (gate_check,path_check,previous) if t]
        return {**route,"arrival_scope":"exterior","permission_verified_at_site":False,
                "interior_access_granted":False,
                "arrival_estimate_local":arrival.isoformat(),
                "revalidate_at":min(checks).isoformat() if checks else None}
    return refuse("UNKNOWN_START" if not proposals and not start else "NO_LEGAL_ROUTE")
