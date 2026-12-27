"""Run a live-clock browser test when a reviewed official Yard notice arrives.

The origin is a test click on surveyed geometry. The Yard notice bytes and
calendar date are current. No physical walk or on-site gate change is asserted.
"""
from datetime import datetime
from hashlib import sha256
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"demo/engine"))
from harvard_notices import NY
from harvard_official_alignment import campus_geometries
from harvard_yard_policy import DEFAULT_POLICY, YardPolicy
from playwright.sync_api import sync_playwright


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("campus",type=Path)
    parser.add_argument("--port",type=int,default=8918)
    parser.add_argument("--chromium",type=Path)
    parser.add_argument("--active-poll-ms",type=int,choices=(2000,14000),default=2000)
    parser.add_argument("--import-delay-ms",type=int,default=0,
                        help="Wait this long after the first gate refusal before importing its review")
    parser.add_argument("--skip-screenshots",action="store_true")
    parser.add_argument("--via-morgan",action="store_true",help="Test the reviewed Morgan Gate crossing")
    parser.add_argument("--street-start",type=int,help="Use a verified OSM sidewalk origin for a cross-source route")
    args=parser.parse_args()
    now=datetime.now(NY)
    policy=YardPolicy.load().view(now)
    if not policy or not policy["public_access_posted"]:
        parser.error("Current clock is outside the reviewed public Yard window")
    folder=args.output.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    reviewed=folder/"operator_review.json"
    source=DEFAULT_POLICY.read_bytes()
    url=f"http://127.0.0.1:{args.port}"
    _,paths,_=campus_geometries(args.campus.resolve())
    if args.street_start is not None:
        from harvard_graph import CambridgeGraph
        point=CambridgeGraph().positions[args.street_start]
    elif args.via_morgan:
        from harvard_official_alignment import features
        from harvard_graph import PROJECT
        lines=features(args.campus,"widener_pathways.json")
        point=PROJECT.transform(*lines[36957]["geometry"]["paths"][0][-1])
    else:
        point=paths[36905][0][0]
    marks={}
    with (folder/"server.log").open("wb") as log:
        process=subprocess.Popen([
            sys.executable,"-B",str(ROOT/"demo/start.py"),"--walk","--quiet","--port",str(args.port),
            "--walk-campus",str(args.campus.resolve()),"--walk-yard-review",str(reviewed),
        ],cwd=ROOT,stdout=log,stderr=log)
        try:
            for _ in range(65):
                if process.poll() is not None:
                    raise RuntimeError(f"Local server exited with {process.returncode}")
                try:
                    with urlopen(url+"/walk/status",timeout=1) as response:
                        first=json.load(response)
                        break
                except OSError:
                    time.sleep(.25)
            else:
                raise RuntimeError("Local server remained unavailable")
            assert first["yard_access"] is None
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path=str(args.chromium) if args.chromium else None)
                page=browser.new_page(viewport={"width":1440,"height":920},device_scale_factor=1)
                if args.active_poll_ms == 14000:
                    def old_poll(route):
                        response=route.fetch()
                        original=response.text()
                        assert original.count("queueStatus(2000)") == 1
                        assert original.count("active ? 2000 : 14000") == 1
                        legacy=original.replace("queueStatus(2000)","queueStatus(14000)").replace(
                            "active ? 2000 : 14000","active ? 14000 : 14000")
                        route.fulfill(response=response,body=legacy)
                    page.route("**/walk.js",old_poll)
                page.goto(url+"/walk",wait_until="networkidle")
                page.select_option("#destination","morgan_gate" if args.via_morgan else "solomon_gate")
                page.select_option("#identity","visitor")
                canvas=page.locator("#campus")
                viewport=canvas.bounding_box()
                factor=min(viewport["width"]/438,viewport["height"]/375)
                x=viewport["width"]/2+(point[0]-325720)*factor
                y=viewport["height"]/2-(point[1]-4693440)*factor
                canvas.click(position={"x":x,"y":y})
                with page.expect_response("**/walk/plan") as pending:
                    page.click("#navigate")
                before=pending.value.json()
                assert before["status"]=="GATE_ACCESS_UNCERTAIN",before
                page.get_by_text("Check Yard access",exact=True).wait_for()
                if not args.skip_screenshots:
                    page.screenshot(path=folder/"01_before_review.png",full_page=True)
                interim=folder/"operator_review.new"
                interim.write_bytes(source)
                if args.import_delay_ms:
                    page.wait_for_timeout(args.import_delay_ms)
                with page.expect_response("**/walk/plan",timeout=43000) as pending:
                    marks["review_imported_local"]=datetime.now(NY).isoformat()
                    import_ns=time.perf_counter_ns()
                    interim.replace(reviewed)
                after=pending.value.json()
                marks["response_elapsed_ms"]=(time.perf_counter_ns()-import_ns)/1_000_000
                assert after["status"]=="ROUTE",after
                assert after["gate_arc_ids"],after
                if args.street_start is not None:
                    assert after["native_arc_ids"] and after["street_junction"],after
                assert after["source_status"]["yard_access"]["review_sha256"]==sha256(source).hexdigest()
                gate_label = "Morgan Gate · Yard-side junction" if args.via_morgan else "Solomon Gate · Yard-side threshold"
                page.get_by_text(gate_label,exact=True).wait_for()
                marks["route_received_local"]=datetime.now(NY).isoformat()
                if not args.skip_screenshots:
                    page.screenshot(path=folder/"02_after_review.png",full_page=True)
                browser.close()
            receipt={"test_clock":"actual local time; test coordinates only",
                     "test_osm_start":args.street_start,
                     "active_poll_ms":args.active_poll_ms,"import_delay_ms":args.import_delay_ms,
                     "source_sha256":sha256(source).hexdigest(),"official_source":policy["source"],
                     "public_access_source":policy["public_source"],"origin_xy":point,
                     "before":before,"after":after,"observations":marks,
                     "interpretation":"The browser received a current reviewed notice, reran its route request without user re-submission, and computed a surveyed gate path. The site's physical gate state was not observed."}
            (folder/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
            print("BROWSER UPDATE VERIFIED",before["status"],after["status"],after["distance_m"])
        finally:
            process.terminate()
            process.wait(timeout=15)


if __name__=="__main__":
    main()
