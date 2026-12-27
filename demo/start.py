"""Loopback-only E9 adapter. All geometry in the map API is EPSG:26919."""
import os,sys,threading,webbrowser,uuid,traceback,argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
ROOT=Path(__file__).resolve().parent
LAUNCH_DIR=Path.cwd()
os.environ['PROJ_NETWORK']='OFF'
os.chdir(ROOT/'engine')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(1,str(ROOT.parent))
from main import run,raw,tags,ways,P,Point,Polygon,index,sha,json,shape,transform,xy
from CV_HANDOFF.validate_prediction import massgis
from cv import colab_results
import library
from harvard_live import LiveNavigation
from harvard_guide import GuideReplay, inspect_entrance
from harvard_halls import HALL_PHOTOS, hall_catalog
from harvard_hall_vision import VIEWS as HALL_VIEWS, image_bytes, available, inspect_hall, saved_match
from harvard_memorial_coverage import river_context
LOCK=threading.Lock()
def basemap():
    features=[]
    for i,w in ways.items():
        t=tags(w)
        kind='building' if 'building' in t else t.get('highway')
        if not kind:continue
        pts=[P[n] for n in w['nodes']]
        center=None
        if kind=='building' and len(pts)>3:center=list(Polygon(pts).centroid.coords[0])
        features.append([i,kind,pts,t.get('name',''),center])
    trees=[P[n['id']] for n in raw if n['type']=='node' and tags(n).get('natural')=='tree']
    def roads(view):
        return {e['way'] for _,_,e in json.loads(Path('data/results/'+view+'_graph.json').read_bytes())}
    return dict(features=features,trees=trees,index=index,removed=list(roads('C1')-roads('C2')))
MAP=basemap()
library.assets['features']=MAP['features']
def image(a):
    if a:
        p=ROOT/'local'/a['png_member']
        if p.is_file() and sha(p)==a['png_sha256']:return p

MAP['manual_ready'] = [s for s,a in massgis.items() if image(a)]
MAP['aerial'] = {s:massgis[s] for s in MAP['manual_ready']}
# Human-reviewed demonstration input, tied to the exact original MassGIS image.
U5_EXAMPLE = dict(image_id='U5_MA23',
    image_sha256='45276a10c5c4ec8dc5bb4c27d54aa07aecce2f80c39d94927a6066bc2e2d99f4',
    box=[545,135,756,310])
MAP['manual_examples'] = {}
if ('U5' in MAP['manual_ready'] and massgis['U5']['image_id']==U5_EXAMPLE['image_id']
        and massgis['U5']['png_sha256']==U5_EXAMPLE['image_sha256']):
    MAP['manual_examples']['U5'] = U5_EXAMPLE
MAP['final_report'] = colab_results.FINAL
MAP['gallery'] = colab_results.gallery_samples()
GALLERY_ROUTES = {f'/training/{i}.jpg':item for i,item in enumerate(MAP['gallery'])}
MAP['cv_ready'] = [s for s,a in massgis.items() if image(a) and (ROOT/'local/baseline/model.json').is_file()]
for source,version in colab_results.SOURCES.items():
    MAP[source+'_ready'] = [s for s,a in massgis.items() if image(a) and
        (colab_results.live_ready(version) if source.startswith('live') else colab_results.available(s,a,version))]
def manual_region(scene, item):
    from cv.predict import document
    a = massgis[scene]
    if not image(a) or item.get('image_id') != a['image_id'] or item.get('image_sha256') != a['png_sha256']:
        raise ValueError('人工框与当前航片不匹配')
    box = item['box']
    w,h = a['size_wh']
    if (not isinstance(box,list) or len(box)!=4 or any(type(x) not in (int,float) for x in box)
            or not (0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)):
        raise ValueError('框选范围无效')
    doc = document(a, 'manual-region', [])
    doc.update(source='MANUAL', predictions=[dict(prediction_id='manual-1', class_name='entrance_region',
               geometry_type='bbox_xyxy', values=box, confidence=None)])
    return json.dumps(doc,allow_nan=False).encode()


def source_label(src):
    # Derive provenance from the selected server branch, never from an uploaded document.
    if src in colab_results.SOURCES:
        version = colab_results.SOURCES[src]
        return ('YOLO 实时推理' if src.startswith('live') else 'YOLO 缓存预测') + ' · ' + ('最终版' if version == 'final' else version)
    return {'manual_example':'人工示例框 · 未使用 YOLO', 'manual':'用户手动框选',
            'file':'外部 JSON · 未核验', 'registered':'OSM 登记门',
            'history':'历史模拟框回放', 'cv':'本地航片匹配 · 非 YOLO'}.get(src, '模拟控制输入')


def calculate(q,payload):
    s=q['scene'];v=q['view'];src=q['source'];start=q['start'];user=q['user']
    if s not in index or start not in ('north','east','west') or user not in ('permit_stairs','ordinary_visitor','step_free'):raise ValueError('选择无效')
    if v not in ('C1','D1','C2') or (s=='U4' and (v!='C1' or start!='north')):raise ValueError('该场景无冻结请求')
    folder=ROOT/'sessions'/uuid.uuid4().hex
    folder.mkdir(parents=True)
    opts=dict(scene=s,map_view=v,start=start,user_profile=user,entrance_source='predicted')
    version=colab_results.SOURCES.get(src)
    external=src in ('file','cv','manual','manual_example') or version is not None
    if external:
        if version:
            if not image(massgis[s]):raise ValueError('航片不匹配')
            if src.startswith('live'):
                if not colab_results.live_ready(version):raise ValueError('请先验证本机模型')
                payload=colab_results.infer(s,massgis[s],folder,version)
            else:
                payload=colab_results.saved(s,massgis[s],version)
        if src=='manual':payload=manual_region(s,json.loads(payload))
        if src=='manual_example':
            if s not in MAP['manual_examples']:raise ValueError('该场景没有匹配的人工示例')
            payload=manual_region(s,MAP['manual_examples'][s])
        if src=='cv':
            from cv.baseline import infer_scene
            payload=json.dumps(infer_scene(massgis[s]),allow_nan=False).encode()
        path=folder/'upload.json'
        path.write_bytes(payload)
        opts.update(provider='file',prediction_file=os.path.relpath(path))
    elif src=='registered' and v=='D1':opts.update(entrance_source='registered')
    elif src=='history':opts.update(case='historical_box')
    elif src in ('U5_3_N','roadmid','far') and s=='U5':opts.update(case=src)
    else:raise ValueError('来源不适用')
    z=run(opts,folder/'last')
    direct=run(dict(opts,mode='direct_to_entrance'),folder/'direct') if z['attachment'] else None
    for r in [z,direct]:
        if r and external and (r['external_sha']!=sha(path) or r['decision']['source']!='EXTERNAL_UNVERIFIED'):raise ValueError('上传校验失败')
    a=z['attachment'];b=direct and direct['attachment']
    comparable=bool(a and b and z['cache_key']==direct['cache_key'] and z['front']['start']==direct['front']['start']
        and all(a[k]==b[k] for k in ('input','prediction_id','semantic','actual_end')) and z['metrics'].get('graph_total_m') is not None)
    def line(hit):
        return [hit['arcs'][0]['xy'][0]]+[e['xy'][1] for e in hit['arcs']] if hit and hit['arcs'] else []
    rows=[]
    for c in z['candidates']:
        wall=c.get('inference',{}).get('candidate_wall') or c.get('wall')
        rows.append(dict(raw=c['raw'],metric=c.get('metric'),wall=transform(xy,shape(wall)).__geo_interface__ if wall else None,decoded=c.get('decoded'),status=c['status']))
    doc=z['original']
    info=z['image_binding']
    result=dict(id=folder.name,entrance_source=src,source_label=source_label(src),scene=s,view=v,start_id=start,user=user,decision=z['decision'],metrics=z['metrics'],front=z['front'].get('xy',[]),start=P[z['front']['start']],
        back=line(a),direct=line(b) if comparable else [],direct_m=direct['metrics']['direct_m'] if comparable else None,
        target=a and a['actual_end'],semantic=a and a['semantic'],rows=rows,sha=z['external_sha'],image_id=doc.get('image_id') if isinstance(doc,dict) else None,
        model_version=doc.get('model_version') if isinstance(doc,dict) else None,
        selected_id=a and a['prediction_id'],credit=info and info.get('credit'),
        provider=z['request']['provider'] if src!='registered' else 'OSM',image_available=bool(image(info)),comparable=comparable)
    (folder/'response.json').write_text(json.dumps(result,allow_nan=False),encoding='utf8')
    return result
ENTRANCE_PHOTOS = frozenset({"houghton-east-main.jpg", "lamont-quincy-facade.jpg", "lamont-quincy-2012.jpg",
                             "widener-north-main.jpg", "widener-massachusetts-avenue.jpg"})


class Handler(BaseHTTPRequestHandler):
    def walking(self):
        with self.server.walk_lock:
            if self.server.walk is None:
                self.server.walk=LiveNavigation(notice_folder=self.server.walk_notice_folder,
                                               campus_sources=self.server.walk_campus_sources,
                                               **self.server.walk_options)
                self.server.walk.start()
            return self.server.walk
    def send(self,body,mime='application/json',code=200):
        if not isinstance(body,bytes):body=json.dumps(body,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/guide', '/guide.css', '/guide.js', '/guide-map.js'):
            name = 'guide.html' if path == '/guide' else path[1:]
            mime = {'.html':'text/html', '.js':'text/javascript', '.css':'text/css'}[Path(name).suffix]
            return self.send((ROOT/'web'/name).read_bytes(), mime+'; charset=utf-8')
        if path == '/guide/config':
            from harvard_yard_connector import load_yard_area
            graph = self.walking().nav.graph
            matched=available(graph,self.walking().surveyed) if self.walking().surveyed else {}
            views={key:HALL_VIEWS[key] for key in matched}
            halls={key:{**hall,"doors":[d for d in hall["doors"] if d["node"] in matched[key]]}
                   for key,hall in hall_catalog(graph).items() if key in matched}
            return self.send(dict(
                trees=MAP["trees"], views=views, model=library.assets["ready"],
                halls=halls, matched=matched,
                approaches={key:saved_match(graph,self.walking().surveyed,key)["approach_candidates"]
                            for key in matched},
                yard=list(load_yard_area().exterior.coords),
                anchors={"gate":graph.positions.get(688404539), "brattle":graph.positions.get(7628615011),
                         "quincy":[325857.2603848012,4693349.983372017]},
                replay=bool(self.server.walk_campus_sources and self.server.walk_options.get("crosswalk_network"))))
        if path=='/walk/status':
            return self.send(self.walking().snapshot()[1])
        if path=='/walk/map':
            extra=[]
            for i,w in ways.items():
                t=tags(w)
                points=[P[n] for n in w['nodes']]
                if len(points)<2:
                    continue
                if t.get('barrier') in ('wall','fence','hedge') and not t.get('building'):
                    extra.append([i,'boundary',points,t.get('name',''),None])
                if len(points)>3 and w['nodes'][0]==w['nodes'][-1] and (
                    t.get('leisure') in ('garden','park') or t.get('landuse') in ('grass','meadow')
                ):
                    extra.append([i,'green',points,t.get('name',''),None])
            walking=self.walking()
            graph=walking.nav.graph
            for i, nodes in getattr(graph, 'reviewed_visual_walks', {}).items():
                extra.append([i,'footway',[graph.positions[n] for n in nodes],'',None])
            for i, nodes in getattr(graph, 'reviewed_visual_buildings', {}).items():
                extra.append([i,'building',[graph.positions[n] for n in nodes],'',None])
            for i, u, v in getattr(graph, 'jfk_visual_walks', ()):
                extra.append([i,'footway',[graph.positions[u],graph.positions[v]],'',None])
            if getattr(graph, 'jfk_background', None):
                mapped_ids = {f[0] for f in (*MAP['features'], *extra)}
                extra.extend(f for f in graph.jfk_background if f[0] not in mapped_ids)
            if getattr(graph, 'quincy_focus', None):
                mapped_ids = {f[0] for f in (*MAP['features'], *extra)}
                extra.extend(f for f in graph.quincy_context if f[0] not in mapped_ids)
                for i, u, v in graph.quincy_walks:
                    extra.append([i,'footway',[graph.positions[u],graph.positions[v]],'',None])
            for i, u, v in getattr(graph, 'church_walks', ()):
                extra.append([i,'footway',[graph.positions[u],graph.positions[v]],'',None])
            hks = walking.hks_approach
            if hks:
                extra.append([1808,'campus_approach',hks.points,'Harvard Kennedy School',None])
            if walking.surveyed:
                local=walking.surveyed.graph
                for i,w in local.ways.items():
                    extra.append([i,'campus_approach',[local.positions[n] for n in w['nodes']],'',None])
            return self.send(dict(features=MAP['features']+extra,
                                  jfk_view_center=getattr(graph, 'jfk_view_center', None),
                                  river_coverage=river_context(graph),
                                  east_river_focus=getattr(graph, 'east_river_focus', None),
                                  quincy_focus=getattr(graph, 'quincy_focus', None),
                                  hks_focus=hks.focus if hks else None))
        if path in ('/walk','/walk.js','/walk.css'):
            f,mime={'/walk':('walk.html','text/html'),'/walk.js':('walk.js','text/javascript'),
                    '/walk.css':('walk.css','text/css')}[path]
            return self.send((ROOT/'web'/f).read_bytes(),mime+'; charset=utf-8')
        if path.startswith('/walk/entrance-photo/'):
            name=path.removeprefix('/walk/entrance-photo/')
            if name in ENTRANCE_PHOTOS or name in HALL_PHOTOS:
                photo=ROOT/'web'/'entrance_photos'/name
                if photo.is_file():return self.send(photo.read_bytes(),'image/jpeg')
            return self.send_error(404)
        if path=='/library':return self.send(library.assets)
        for hall, view in HALL_VIEWS.items():
            if path == "/" + view["image_id"] + ".png":
                return self.send(image_bytes(hall), "image/png")
        if path=='/library.png':
            return self.send((library.DATA/(library.binding['image_id']+'.png')).read_bytes(),'image/png')
        if path in ('/lamont','/lamont.js','/lamont.css'):
            f,mime={'/lamont':('lamont.html','text/html'),'/lamont.js':('lamont.js','text/javascript'),'/lamont.css':('lamont.css','text/css')}[path]
            return self.send((ROOT/'web'/f).read_bytes(),mime+'; charset=utf-8')
        if path=='/map':return self.send(MAP)
        if path in GALLERY_ROUTES:
            try:return self.send(colab_results.gallery_image(GALLERY_ROUTES[path]),'image/jpeg')
            except (OSError,ValueError):return self.send_error(404)
        if path in ('/val_batch0_labels.jpg','/val_batch0_pred.jpg'):
            try:return self.send(colab_results.final_artifact(path[1:]),'image/jpeg')
            except (OSError,ValueError):return self.send_error(404)
        for s in index:
            for name,info in [(s,index[s]),(index[s]['image_id'],index[s]),(massgis[s]['image_id'],massgis[s])]:
                if path=='/'+name+'.png':
                    p=image(info)
                    if p:return self.send(p.read_bytes(),'image/png')
        types={'/':'text/html; charset=utf-8','/control.js':'text/javascript','/vision.js':'text/javascript','/app.js':'text/javascript','/style.css':'text/css','/icon.svg':'image/svg+xml'}
        if path in types:return self.send((ROOT/'web'/('index.html' if path=='/' else path[1:])).read_bytes(),types[path])
        self.send_error(404)
    def do_POST(self):
        u=urlsplit(self.path)
        if u.path not in ('/plan','/library','/walk/plan','/guide/vision','/guide/replay','/guide/notice') or self.headers.get('Origin') not in (None,'http://127.0.0.1:'+str(self.server.server_port)):return self.send_error(403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<=n<=1048576:raise ValueError('文件过大')
            data=self.rfile.read(n)
            if u.path == '/guide/notice':
                from harvard_advisories import preview_notice
                try:
                    return self.send({"items":preview_notice(json.loads(data))})
                except (TypeError, ValueError, KeyError, IndexError, OverflowError):
                    return self.send({"error":"INVALID_NOTICE"},code=400)
            if u.path == '/guide/replay':
                return self.send(self.server.guide.solve(json.loads(data)))
            if u.path == '/guide/vision':
                payload = json.loads(data)
                key,method=payload["building"],payload["method"]
                if key in HALL_VIEWS and method!="sample":
                    app=self.walking()
                    if method=="saved":
                        return self.send(saved_match(app.nav.graph,app.surveyed,key))
                    with LOCK:
                        return self.send(inspect_hall(app.nav.graph,key,method,payload.get("box"),app.surveyed))
                with LOCK:
                    result = inspect_entrance(payload, calculate, library, massgis, self.walking().nav.graph)
                return self.send(result)
            if u.path=='/walk/plan':
                try:
                    return self.send(self.walking().plan(json.loads(data)))
                except (ValueError,KeyError,TypeError,OverflowError):
                    return self.send(dict(error='INVALID_INPUT'),code=400)
            if u.path=='/library':
                try:
                    with LOCK:result=library.plan(json.loads(data))
                except (ValueError,KeyError,TypeError,IndexError) as exc:
                    return self.send(dict(error='MODEL_NOT_READY' if str(exc)=='MODEL_NOT_READY' else 'INVALID_INPUT'),code=400)
                except Exception:
                    traceback.print_exc()
                    return self.send(dict(error='PROCESS_FAILED'),code=500)
                return self.send(result)
            with LOCK:result=calculate({k:v[0] for k,v in parse_qs(u.query).items()},data)
            self.send(result)
        except Exception:
            traceback.print_exc()
            self.send(dict(error='请求失败，请检查场景与输入'),code=400)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--port',type=int,default=8899)
    ap.add_argument('--quiet',action='store_true')
    ap.add_argument('--guide',action='store_true',help='Open the integrated campus map')
    ap.add_argument('--walk',action='store_true',help='Open the Harvard walking navigation page')
    ap.add_argument('--walk-notices',type=Path,help='Optional folder of local copies of official notices')
    ap.add_argument('--walk-reviewed-closures',type=Path,help='Operator-reviewed official pedestrian closure schedule for the loaded graph')
    ap.add_argument('--walk-campus',type=Path,help='Optional internal copy of checked Harvard campus geometry')
    ap.add_argument('--walk-yard-review',type=Path,help='Local reviewed seasonal Yard record, re-read after update')
    ap.add_argument('--walk-crosswalks',type=Path,help='Reviewed Brattle Street approaches and alternate crossing')
    ap.add_argument('--walk-jfk',type=Path,help='Reviewed mapped inland pedestrian approaches from JFK and Memorial Drive')
    ap.add_argument('--walk-jfk-detour',type=Path,help='Reviewed zebra crossings and sidewalks around 48 JFK Street')
    ap.add_argument('--walk-eliot-house-crossing',type=Path,help='Reviewed permanent signalized crossing at JFK and Memorial Drive')
    ap.add_argument('--walk-east-river',type=Path,help='Optional mapped eastward river approach to Harvard')
    ap.add_argument('--walk-quincy-approach',type=Path,help='Reviewed Quincy sidewalk approach to Harvard Yard')
    ap.add_argument('--walk-church-approach',type=Path,help='Reviewed Church sidewalk connection to Garden Street')
    ap.add_argument('--walk-hks-campus',type=Path,help='Directory with the reviewed HKS campus pathways and entrance points')
    ap.add_argument('--walk-hks-join',type=Path,help='Verified municipal sidewalk connection from JFK to the HKS walkway')
    ap.add_argument('--walk-yard-link',type=Path,help='Locally restored and reviewed Harvard Yard stairs connector')
    ap.add_argument('--walk-state',type=Path,help='SQLite file for accepted official restriction and recovery evidence')
    ap.add_argument('--walk-weekly-minutes',action='store_true',help='Show the latest Cambridge weekly report as a review-only advisory')
    ap.add_argument('--walk-experimental-early-yard',action='store_true',
                    help='Trial scope-checked Yard directions while the Brattle project notice loads')
    args=ap.parse_args()
    if args.walk_jfk and not args.walk_crosswalks:
        ap.error('--walk-jfk requires --walk-crosswalks')
    if args.walk_jfk_detour and not args.walk_jfk:
        ap.error('--walk-jfk-detour requires --walk-jfk')
    if args.walk_eliot_house_crossing and not args.walk_jfk_detour:
        ap.error('--walk-eliot-house-crossing requires --walk-jfk-detour')
    if args.walk_east_river and not args.walk_eliot_house_crossing:
        ap.error('--walk-east-river requires --walk-eliot-house-crossing')
    if args.walk_yard_link and not args.walk_campus:
        ap.error('--walk-yard-link requires --walk-campus')
    if args.walk_quincy_approach and not (args.walk_crosswalks and args.walk_yard_link):
        ap.error('--walk-quincy-approach requires --walk-crosswalks and --walk-yard-link')
    if args.walk_church_approach and not args.walk_crosswalks:
        ap.error('--walk-church-approach requires --walk-crosswalks')
    httpd=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    httpd.walk_notice_folder=(LAUNCH_DIR/args.walk_notices).resolve() if args.walk_notices else None
    httpd.walk_campus_sources=(LAUNCH_DIR/args.walk_campus).resolve() if args.walk_campus else None
    state_path=(LAUNCH_DIR/args.walk_state).resolve() if args.walk_state else (
        ROOT/"local"/f"walk-notices-{httpd.server_port}.sqlite3"
    )
    httpd.walk_options={"notice_state_path":state_path}
    if args.walk_weekly_minutes:
        httpd.walk_options["weekly_minutes"]=True
    if args.walk_experimental_early_yard:
        httpd.walk_options["early_kiosk_route"]=True
    if args.walk_reviewed_closures:
        httpd.walk_options["reviewed_footway"]=(LAUNCH_DIR/args.walk_reviewed_closures).resolve()
    if args.walk_yard_review:
        httpd.walk_options["yard_review_path"]=(LAUNCH_DIR/args.walk_yard_review).resolve()
    if args.walk_crosswalks:
        httpd.walk_options["crosswalk_network"]=(LAUNCH_DIR/args.walk_crosswalks).resolve()
    if args.walk_jfk:
        httpd.walk_options["jfk_network"]=(LAUNCH_DIR/args.walk_jfk).resolve()
    if args.walk_jfk_detour:
        httpd.walk_options["jfk_detour"]=(LAUNCH_DIR/args.walk_jfk_detour).resolve()
    if args.walk_eliot_house_crossing:
        httpd.walk_options["jfk_eliot_crossing"]=(LAUNCH_DIR/args.walk_eliot_house_crossing).resolve()
    if args.walk_east_river:
        httpd.walk_options["east_river"]=(LAUNCH_DIR/args.walk_east_river).resolve()
    if args.walk_quincy_approach:
        httpd.walk_options["quincy_approach"]=(LAUNCH_DIR/args.walk_quincy_approach).resolve()
    if args.walk_church_approach:
        httpd.walk_options["church_approach"]=(LAUNCH_DIR/args.walk_church_approach).resolve()
    if args.walk_hks_campus:
        httpd.walk_options["hks_campus"]=(LAUNCH_DIR/args.walk_hks_campus).resolve()
    if args.walk_hks_join:
        httpd.walk_options["hks_join"]=(LAUNCH_DIR/args.walk_hks_join).resolve()
    if args.walk_yard_link:
        httpd.walk_options["yard_connector"]=(LAUNCH_DIR/args.walk_yard_link).resolve()
    httpd.walk_lock=threading.Lock()
    httpd.guide=GuideReplay(httpd.walk_campus_sources, httpd.walk_options)
    httpd.walk=None
    if args.walk:
        httpd.walk=LiveNavigation(notice_folder=httpd.walk_notice_folder,campus_sources=httpd.walk_campus_sources,
                                  **httpd.walk_options)
        httpd.walk.start()
    url='http://127.0.0.1:'+str(httpd.server_port)
    print(url,flush=True)
    if not args.quiet:webbrowser.open(url+('/guide' if args.guide else '/walk' if args.walk else '/lamont'))
    httpd.serve_forever()
