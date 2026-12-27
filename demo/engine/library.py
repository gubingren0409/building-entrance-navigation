"""Lamont adapter. Separate module instances isolate the historical E9 registries."""
import json, math, os, subprocess, time, hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from cv import colab_results as cv
from demo.engine import routing as R
from demo.engine.CV_HANDOFF import validate_prediction as contract
from map7 import decode, rect, xyfn
from infer import infer
from common import get, sha, Polygon, LineString, mapping, xy, shape
from route_end import path_for, inspect

DATA = Path(__file__).resolve().parents[1] / 'lamont'
manifest = get(DATA/'manifest.json')
for name, digest in manifest.items():
    if sha(DATA/name) != digest:
        raise ValueError('Resource changed: '+name)
binding = get(DATA/'binding.json')
scene = get(DATA/'masked.json')
bid = scene['building_id']
if bid != binding['building'] or binding['crs'] != 'EPSG:26919':
    raise ValueError('Scene mismatch')
contract.massgis = {'LAMONT': binding}
arcs = get(DATA/'graph.json')
R.get = lambda f: arcs if f=='data/results/C1_graph.json' else get(f)
R.viewdata = lambda *_: scene
R.registry = lambda *_: []
key = ('LAMONT',sha(DATA/'manifest.json'),'EPSG:26919','C1','permit_stairs',R.LIMIT)
building = R.ways[int(bid.split('/')[1])]
assets = dict(binding=binding, building=scene['objects'][bid]['geometry'],
              roads=[[R.P[a],R.P[b]] for a,b,_ in arcs if a<b],
              ready=cv.live_ready('final'))

def original(dest, start):
    root = DATA/dest
    q = next(x for x in get(root/'plan.json') if x['case']==start)
    req = get(root/(start+'_request.json'))
    path = root/(start+'.json')
    doc = get(path)
    if (req['raw']!=sha(path) or req['case']!=q or req['path']!=path_for(q)+'&annotations=nodes'
            or inspect(q,doc)['status']!='ENDPOINTS_AGREE'):
        raise ValueError('OSRM binding')
    route = doc['routes'][0]
    line = [xy(*p) for p in route['geometry']['coordinates']]
    return dict(q, status='Ok', xy=line, T=line[-1], O=R.P[q['start']],
                ids=route['legs'][0]['annotation']['nodes'], distance=route['distance'],
                geometry_m=LineString(line).length)

def detect(conf, scene_id='LAMONT'):
    if scene_id not in ('LAMONT', 'sever', 'university', 'harvard','lehman','matthews','straus','widener','houghton'):
        raise ValueError('SCENE')
    if not cv.live_ready('final'):
        raise ValueError('MODEL_NOT_READY')
    script = Path(cv.__file__).with_name('predict.py')
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)/'results'
        env = dict(os.environ, YOLO_CONFIG_DIR=tmp, YOLO_OFFLINE='true',
                   YOLO_AUTOINSTALL='false', ULTRALYTICS_SAFE_LOAD='true',
                   OMP_NUM_THREADS='4', MKL_NUM_THREADS='4', CUDA_VISIBLE_DEVICES='-1')
        cmd = [cv.PYTHON,'-I','-B',script,cv.directory('final')/'best.pt',folder,
               '--scene',scene_id,'--imgsz','960','--conf',str(conf)]
        subprocess.run(cmd,env=env,cwd=tmp,check=True,timeout=90)
        raw = get(folder/(scene_id+'.raw.json'))
        if raw['weights_sha256']!=cv.MODELS['final'][0] or raw['params']['conf']!=conf:
            raise ValueError('MODEL_FAILURE')
        return get(folder/(scene_id+'.json')), raw

def candidates(doc, method):
    rows = contract.validate(doc,'LAMONT',decode)
    f,_ = xyfn(binding['gdal_geo_transform'])
    for row in rows:
        poly = Polygon([f(*p) for p in rect(row['decoded']['original'])])
        query = dict(sample_id=scene['sample_id'], building_id=bid,
                     prediction_id=row['raw']['prediction_id'], source='EXTERNAL_UNVERIFIED',
                     geometry_type='Polygon', geometry=mapping(poly),
                     purpose='APPROACH_OUTSIDE', crs=binding['crs'])
        row.update(region=mapping(poly),wall=mapping(poly.intersection(shape(assets['building']).exterior)),
                   inference=infer(scene,query,get('masked/rules.json'),[method])[0])
    return rows

def solve(front, target):
    result = {}
    for name, mode in [('direct','direct_to_entrance'),('back','last_segment')]:
        a = R.solve(key,front,mode,target,'door_point')
        result[name] = a
        if a['status']!='BOUND':
            continue
        a['length'] = sum(math.dist(*e['xy']) for e in a['arcs'])
        a['connector'] = sum(e['weight'] for e in a['arcs'] if e['kind']=='SUPPORTED_CONNECTOR')
        if name=='back':
            a['total'] = front['distance']+a['length']
            ids = front['ids']
            graph = R.network(key)[0]
            if ids[0]==front['start'] and all(graph.has_edge(u,v) for u,v in zip(ids,ids[1:])):
                trace = [R.P[j] for j in ids[:-1]]+[a['alignment']['projection'],front['T']]
                a['graph_total'] = LineString(trace).length+a['cost']
    return result

def compare(front, permit_both):
    # D1 only. Explicit A/B identities are used solely for the comparison.
    doors = {}
    for name,node in [('A',8723387678),('B',11038367331)]:
        tags = R.tags(R.nodes[node])
        if (node not in building['nodes'] or tags.get('entrance')!='yes'
                or tags.get('foot',tags.get('access')) not in (None,'yes','permit')
                or tags.get('level','0')!='0'):
            continue
        if name=='B' and not permit_both:
            continue
        doors[name] = dict(node=node, tags=tags, point=R.P[node], **solve(front,R.P[node]))
    winners = {}
    for mode in ['direct','back']:
        ok = [k for k,v in doors.items() if v[mode]['status']=='BOUND']
        winners[mode] = min(ok,key=lambda k:doors[k][mode]['cost'],default=None)
    return dict(doors=doors,winners=winners)

def plan(data):
    start,dest,source = data['start'],data['dest'],data['source']
    method = data.get('method','M1')
    if start not in ('N','W','E') or dest not in ('junction','centroid') or method not in ('M1','A1'):
        raise ValueError('INPUT')
    front = original(dest,start)
    result = dict(front=front,source=source,dest=dest,method=method,rows=[],status='OSRM_ONLY')
    if source=='traditional':
        return result
    if data['user']!='permit_stairs' or R.tags(building).get('access')!='permit':
        return dict(result,status='ACCESS_DENIED')
    t = time.perf_counter()
    if source in ('live25','live10'):
        doc,result['raw'] = detect(.25 if source=='live25' else .10)
    elif source=='replay':
        doc = get(DATA/'doc.json')
    elif source in ('manual','file'):
        doc = data['document']
    else:
        raise ValueError('SOURCE')
    result.update(doc=doc,inference_s=time.perf_counter()-t)
    t = time.perf_counter()
    rows = candidates(doc,method)
    result.update(rows=rows,status='NO_PREDICTION' if not rows else 'NO_TARGET')
    options = []
    for row in rows:
        m = row['inference']
        if not m['coordinate']:
            continue
        target = m['options'][0]['xy']
        pair = solve(front,target)
        row['routes'] = pair
        if pair['direct']['status']=='BOUND':
            options.append((pair['direct']['cost'],row['raw']['prediction_id'],target,pair))
        else:
            result['status'] = pair['direct']['status']
    if options:
        _,selected,point,pair = min(options)
        result.update(selected=selected,target=point,**pair,status='BOUND' if pair['back']['status']=='BOUND'
                      else pair['back'].get('reason','UNKNOWN_CONNECTION'))
    if data.get('reference') in ('A','AB'):
        result['reference'] = compare(front,data['reference']=='AB')
    result['solve_s'] = time.perf_counter()-t
    return result
