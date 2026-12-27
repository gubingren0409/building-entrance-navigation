"""Regression checks on a running /guide. Do not update its live notice state."""
from pathlib import Path
import argparse
import json
import math
import urllib.request

from playwright.sync_api import sync_playwright


def check(base, folder):
    def api(path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=60))

    cfg = api("/guide/config")
    assert len(cfg["matched"]) == 8
    assert 1727 not in cfg["matched"]["widener"]
    assert any(p.get("nearby_node")==1727 and p.get("object_id")==36956
               for p in cfg["approaches"]["widener"])
    record = {}
    for key, nodes in cfg["matched"].items():
        v = api("/guide/vision",dict(building=key,method="saved"))
        assert v["matches"]==nodes and v["approach_candidates"]==cfg["approaches"][key]
        assert len(v["approach_candidates"])<=3 and v["campus_geometry"]
        scene="gate" if key=="widener" else "houghton" if key=="houghton" else "hall"
        x,y=cfg["anchors"]["quincy" if scene=="houghton" else "gate"]
        query=dict(x=x,y=y,building=key,identity="harvard_id",preferred_door=nodes[0],allow_exterior=True)
        meters=[]
        for i in range(2 if scene=="houghton" else 3):
            r=api("/guide/replay",dict(case=scene,frame=i,query=query))
            assert r["status"]=="ROUTE" and r["door"]["node"]==nodes[0]
            assert math.dist(r["route"][-1],v["target"])<.01
            meters.append(round(r["distance_m"],2))
        if len(meters)==3:
            assert meters[0]==meters[-1] and meters[1]>meters[0]
        record[key]={"meters":meters,"approaches":v["approach_candidates"]}
    archive=Path(__file__).resolve().parent/"guide_data"
    notices=json.loads((archive/"structured_confirmation_inputs.json").read_bytes())
    for item in notices:
        ans=api("/guide/notice",dict(text=item["text"],published=item.get("published_on")))["items"]
        assert all(not r["usable_as_live_update"] for r in ans)
        record[item["id"]]=ans
    assert sum(len(record[x["id"]]) for x in notices)==10
    assert all(r["scope"]=="library_service_room" for r in record["C03"])
    assert record["C06"][0]["mode"]==["motor_vehicle"]
    (folder/"integration.json").write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding="utf8")
    print("Eight buildings, 23 route frames, 6 notice documents passed",flush=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge")
        page=browser.new_page(viewport={"width":1440,"height":900},locale="zh-CN")
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(base+"/guide")
        page.click("[data-start=gate]")
        page.select_option("#dest","widener")
        page.locator('[data-node="1727"]').get_by_text("校方步道接近入口",exact=False).wait_for()
        page.screenshot(path=folder/"choice.png")
        page.click('[data-node="1727"]')
        page.locator("#journey").wait_for()
        before=page.locator("#summary").inner_text()
        page.click("#vision")
        page.locator(".aerial-door").first.wait_for()
        page.wait_for_timeout(550)
        page.screenshot(path=folder/"evidence.png")
        page.click("#aerial-back")
        page.click("#alerts")
        page.click(".notice-reader summary")
        item=notices[2]
        page.fill(".notice-reader textarea",item["text"])
        page.fill(".notice-reader input",item["published_on"])
        page.click(".notice-reader button")
        page.get_by_text("伍德伯里诗歌阅览室 · 关闭",exact=True).wait_for()
        assert page.locator(".notice-reader article").count()==2
        page.screenshot(path=folder/"interpretation.png")
        page.set_viewport_size({"width":390,"height":844})
        page.fill(".notice-reader textarea",notices[-1]["text"])
        page.click(".notice-reader button")
        page.locator(".notice-reader article").get_by_text("机动车",exact=False).wait_for()
        assert page.locator("#modal").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
        page.screenshot(path=folder/"phone.png")
        page.click("#close")
        assert page.locator("#summary").inner_text()==before
        assert not errors,errors
        browser.close()
    print("Browser checks passed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--port",type=int,default=8926)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    check("http://127.0.0.1:"+str(args.port),args.output)
