"""Exercise actual detection, door selection, imagery and schedules against start-guide.cmd."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import json
import argparse

CASES = {"harvard":12303553749,"matthews":12331020584,"lehman":688404503,
         "straus":688404507,"sever":12319794862,"university":12300101716,
         "widener":8723387673,"houghton":1736}


def check(page, port, out):
    base = f"http://127.0.0.1:{port}"
    config = page.request.get(base+"/guide/config").json()
    assert set(config["views"]) == set(CASES)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base+"/guide")
    page.locator("[data-start=gate]").wait_for()
    page.click('[data-start=gate]')
    assert page.locator("#place-list [data-place]").count()==len(CASES)
    page.screenshot(path=out/"destinations.png")
    report = {}
    for key,node in CASES.items():
        page.click("#reset")
        origin = "quincy" if key in ("lamont","houghton") else "gate"
        page.click(f"[data-start={origin}]")
        def vision(method):
            return page.expect_response(lambda r: r.url==base+"/guide/vision"
                and r.request.post_data_json==dict(building=key,method=method),timeout=125000)
        with vision("live" if config["model"] else "saved") as result, vision("saved") as saved:
            page.select_option("#dest",key)
            page.locator("#door-list [data-node]").first.wait_for()
        assert result.value.ok and saved.value.ok, (key,result.value.status,saved.value.status)
        actual = result.value.json()
        assert actual["binding"] == config["views"][key]["image_id"]
        assert node in actual["matches"] and node in saved.value.json()["matches"],key
        assert actual["matches"]==config["matched"][key]
        assert [r for r in actual["boxes"] if r["matched"]]==[r for r in saved.value.json()["boxes"] if r["matched"]]
        assert "航片匹配" in page.locator(f'#door-list [data-node="{node}"]').inner_text()
        with page.expect_response(lambda r: r.url.endswith("/guide/replay") and r.request.post_data_json["query"]["preferred_door"]==node) as route:
            page.click(f'#door-list [data-node="{node}"]')
        path=route.value.json()
        assert path["status"]=="ROUTE" and path["door"]["node"]==node
        import math
        assert math.dist(actual["target"],path["route"][-1])<.01
        assert abs(sum(math.dist(a,b) for a,b in zip(path["route"],path["route"][1:]))-path["distance_m"])<.1
        page.locator("#journey").wait_for()
        page.wait_for_function("document.getElementById('picture').naturalWidth>0")
        page.click("#vision")
        page.locator(".aerial-door").first.wait_for()
        if key in config["halls"]:
            assert page.locator(".aerial-door").count()==len(config["halls"][key]["doors"])
        page.wait_for_timeout(450)
        page.screenshot(path=out/(key+"-map.png"))
        page.click("#aerial-back")
        page.click("#alerts")
        text = page.locator("#content").inner_text()
        expected="寒假关闭" if key=="lehman" else ("全楼开放时间暂未确认" if key in config["halls"] else "演示时段")
        assert expected in text,text
        page.click("#close")
        report[key] = dict(vision=actual["method"],boxes=len(actual["boxes"]),matched=actual.get("matched"),
                           evidence=[r for r in actual["boxes"] if r["matched"]],end=path["route"][-1],
                           route=page.locator("#summary").inner_text(),hours=text.splitlines()[:5])
        if key in config["halls"]:
            for i in (1,2):
                with page.expect_response("**/guide/replay") as updated:
                    page.locator("#frames button").nth(i).click()
                reroute=updated.value.json()
                assert reroute["door"]["node"]==node
                assert math.dist(reroute["route"][-1],actual["target"])<.01
                assert (reroute["route"]!=path["route"])==(i==1)
                report[key]["frame"+str(i)]=reroute["distance_m"]
                page.locator("#journey").wait_for()
        print(key,actual["method"],node,report[key]["evidence"][0]["detector"],flush=True)
        (out/"checks.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    assert not errors,errors


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",default=8926,type=int)
    parser.add_argument("--output",type=Path,required=True)
    opts=parser.parse_args()
    opts.output.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as driver:
        browser=driver.chromium.launch(channel="msedge")
        try:
            check(browser.new_page(viewport={"width":1440,"height":900},locale="zh-CN"),opts.port,opts.output)
        finally:
            browser.close()
