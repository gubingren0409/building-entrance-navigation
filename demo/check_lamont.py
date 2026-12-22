"""Run from the repository root with the navigation interpreter."""
import os, sys, json, csv, math
from copy import deepcopy
from pathlib import Path
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True,exist_ok=True)
os.chdir(Path(__file__).resolve().parent/'engine')
sys.path[:0] = [os.getcwd(),str(Path.cwd().parents[1])]
import library as lib
from common import put
import networkx as nx

base = dict(start='W',source='replay',user='permit_stairs',dest='junction')
def test(name, expected, **overrides):
    data = {**base, **overrides}
    r = lib.plan(data)
    put(out/(name+'.json'),r)
    print(name,r['status'],len(r['rows']),r.get('inference_s'),flush=True)
    assert r['status']==expected
    return r

real=test('real','BOUND',source='live10')
assert len(real['rows'])==2 and real['raw']['params']['imgsz']==960
assert test('default','NO_PREDICTION',source='live25')['raw']['params']['conf']==.25
cache=test('cache','BOUND')
assert math.dist(cache['target'],real['target'])<1e-7
doc=real['doc']
first,second=doc['predictions']
def boxes(name,status,items):
    return test(name,status,source='file',document=dict(doc,predictions=items))
boxes('empty','NO_PREDICTION',[])
boxes('first','BOUND',[first])
boxes('second','NO_TARGET',[second])
assert boxes('reverse','BOUND',[second,first])['target']==real['target']
boxes('wrong','NO_TARGET',[dict(first,values=[1,1,20,20])])
moved=deepcopy(doc['predictions'])
for item in moved:
    item['values']=[z+(350 if j%2==0 else 0) for j,z in enumerate(item['values'])]
boxes('shift','NO_TARGET',moved)
for field in ('image_id','image_sha256','building_id'):
    try:lib.plan(dict(base,source='file',document={**doc,field:'other'}))
    except ValueError:print('rejected',field)
    else:raise AssertionError(field)
for user in ('visitor','step_free'):test(user,'ACCESS_DENIED',user=user)
test('a1','BOUND',method='A1')
g=nx.DiGraph()
for u,v,d in lib.arcs:g.add_edge(u,v,**d)
assert not lib.R.registry('LAMONT')
table=[]
def verify(route,start,end):
    cost=0
    for arc in route['arcs']:
        a,b=arc['xy']
        assert math.dist(a,start)<1e-7
        start=b
        cost+=math.dist(a,b)
    assert abs(cost-route['cost'])<1e-7 and math.dist(start,end)<1e-7
for s in 'NWE':
    test(s+'_centroid','START_CONFLICT',dest='centroid',start=s)
    for group in ['A','AB']:
        r=test(s+group,'BOUND',reference=group,start=s)
        ref=r['reference'];f=r['front'];win=ref['winners']
        assert math.dist(r['target'],ref['doors']['A']['point'])<1e-7
        for name,v in ref['doors'].items():
            for mode in ['direct','back']:
                a=v[mode]
                verify(a,f['O' if mode=='direct' else 'T'],v['point'])
                node=f['start'] if mode=='direct' else f['junction']
                d=nx.single_source_dijkstra_path_length(g,node,weight='weight')[v['node']]
                print(s,group,name,mode,'native',d,'actual',a['cost'])
                if mode=='direct':assert abs(d-a['cost'])<1e-7
        verify(r['direct'],f['O'],r['target'])
        verify(r['back'],f['T'],r['target'])
        for j in range(5):
            mode='back' if j%2 else 'direct'
            door='CV' if j<3 else win[mode]
            a=(r if j<3 else ref['doors'][door])[mode]
            front=f['distance'] if j in [0,1,3] else 0
            length=front+(a['length'] if j else 0)
            prior=table[-1]['total'] if j in [2,4] else None
            reverse=set(zip(f['ids'][1:],f['ids']))
            table.append(dict(start=s,allowed=group,strategy='S'+str(j),target=door if j else 'T',
                status='BOUND' if j else 'NEARBY_ONLY',osrm=front,back=a['length'] if j%2 else 0,
                cost=front+(a['cost'] if j else 0),total=length,graph_total=a.get('graph_total',a['cost']) if j else r['back']['graph_total']-r['back']['cost'],
                saving=prior-length if prior else None,percent=100*(prior-length)/prior if prior else None,
                cv_extra=r['direct']['length']-length if j==4 else None,
                reverse_edge=any((e['u'],e['v']) in reverse for e in a['arcs']) if j%2 else False,
                align=a['alignment']['length'] if j%2 else 0,connector=a['connector'] if j else 0))
with (out/'multi_entrance.csv').open('w',newline='') as file:
    w=csv.DictWriter(file,fieldnames=table[0]);w.writeheader();w.writerows(table)
print('PASS')
