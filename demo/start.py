"""Loopback-only E9 adapter. All geometry in the map API is EPSG:26919."""
import os,sys,threading,webbrowser,uuid,traceback,argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
ROOT=Path(__file__).resolve().parent
os.environ['PROJ_NETWORK']='OFF'
os.chdir(ROOT/'engine')
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(1,str(ROOT.parent))
from main import run,raw,tags,ways,P,Point,Polygon,index,sha,json,shape,transform,xy
from CV_HANDOFF.validate_prediction import massgis
from cv import colab_results
import library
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
class Handler(BaseHTTPRequestHandler):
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
        if path=='/library':return self.send(library.assets)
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
        if u.path not in ('/plan','/library') or self.headers.get('Origin') not in (None,'http://127.0.0.1:'+str(self.server.server_port)):return self.send_error(403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<=n<=1048576:raise ValueError('文件过大')
            data=self.rfile.read(n)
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
    args=ap.parse_args()
    httpd=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    url='http://127.0.0.1:'+str(httpd.server_port)
    print(url,flush=True)
    if not args.quiet:webbrowser.open(url+'/lamont')
    httpd.serve_forever()
