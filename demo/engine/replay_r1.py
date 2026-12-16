"""Run from application. Re-solve and compare with SHA-bound frozen Windows outputs."""
import sys,platform,math,json,copy
from pathlib import Path
from main import get,put,run,sha
from compare_r1 import compare,subset,DEG,METRE
import shapely,pyproj,networkx,numpy,jsonschema,importlib.metadata
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=False)
base=Path('../formal/batch/cases')
hashes=get('../frozen_hashes.json')
assert len(hashes)==158
def record(rows,name,a,b,root=''):
    dif=compare(a,b,root)
    rows[name]=dict(equal=a==b,delta=dif)
def summary(rows):
    return dict(n=len(rows),equal=sum(v['equal'] for v in rows.values()),
        max_deg=max([d for v in rows.values() for k,d in v['delta'].items() if k in DEG] or [0]),
        max_m=max([d for v in rows.values() for k,d in v['delta'].items() if k in METRE] or [0]))
hist={}
for v in ['C1','C2','U4']:
    for m in get('masked/rules.json')['methods']:
        z=run(dict(scene='U4' if v=='U4' else 'U5',map_view='C1' if v=='U4' else v,method=m))
        a=subset(z['candidates'][0]['inference'])
        b=subset(next(x for x in get('tests/history.json')[v] if x['method']==m))
        put(out/'history'/(v+m+'.json'),a)
        record(hist,v+m,a,b,'history')
assert len(hist)==21
batch={}
routes={}
docs=get('mock_dataset.json')
for filename,digest in hashes.items():
    assert sha(base/filename)==digest
    ref=get(base/filename)
    path=out/'cases'/filename
    put(path,run(ref['request']))
    a=get(path)
    record(batch,filename,a,ref)
    batch[filename]['bytes_equal']=sha(path)==digest
    b=a['attachment']
    if b:
        pos=a['front']['T']
        length=0
        for arc in b['arcs']:
            x,y=arc['xy']
            assert pos==x
            d=math.dist(x,y)
            assert abs(d-arc['weight'])<1e-7
            pos=y
            length+=d
        assert math.dist(pos,b['input'])<1e-7 and abs(length-a['metrics']['back_m'])<1e-7
        routes[filename]=dict(length=length,semantic=b['semantic'],group=docs[Path(filename).stem]['group'])
assert len(routes)==66
neg={}
a=get(base/'U5_historical.json')
for name,keys,value in [
    ('id',['attachment','prediction_id'],'OTHER'),('status',['decision','status'],'UNKNOWN'),
    ('degree',['candidates',0,'wgs84','coordinates',0,0,0],-71.0),
    ('metre',['metrics','back_m'],a['metrics']['back_m']+1.1e-7),
    ('nan',['metrics','back_m'],math.nan),('inf',['metrics','total_m'],math.inf),
    ('hash',['image_binding','png_sha256'],'bad'),('arc',['attachment','arcs',0,'u'],'wrong'),
    ('selected',['decision','selected',0],math.nextafter(a['decision']['selected'][0],math.inf))]:
    x=copy.deepcopy(a)
    p=x
    for k in keys[:-1]:p=p[k]
    assert keys[-1] in p if isinstance(p,dict) else True
    p[keys[-1]]=value
    try:compare(x,a)
    except ValueError as e:neg[name]=str(e)
    else:raise AssertionError(name)
s=dict(platform=platform.system(),python=platform.python_version(),
       versions={m:importlib.metadata.version(m) for m in ['shapely','pyproj','networkx','numpy','jsonschema']},
       history=summary(hist),batch=summary(batch),bytes_equal=sum(x['bytes_equal'] for x in batch.values()),
       routes=len(routes),negative=neg)
for name,data in [('history_compare',hist),('batch_compare',batch),('routes',routes),('summary',s)]:put(out/(name+'.json'),data)
print(s)
if '--strict' in sys.argv:assert s['bytes_equal']==158 and s['history']['equal']==21

