"""Offline regression only. List order and scalar types are significant."""
import json, math
FIELDS = ('coordinate','status','candidate_wall','candidate_region','options','evidence')
DEG = set()
for root in ('history','/candidates[]/inference'):
    DEG.update([root+'/coordinate[]',root+'/options[]/lonlat[]'])
    for shape in ('candidate_wall','candidate_region'):
        DEG.update(root+'/'+shape+'/coordinates'+'[]'*i for i in range(1,4))
for shape in ('wall','wgs84','inference/components[]/geometry'):
    DEG.update('/candidates[]/'+shape+'/coordinates'+'[]'*i for i in range(1,4))
METRE = {'/attachment/arcs[]/xy[][]','/candidates[]/binding/arcs[]/xy[][]'}
METRE.update('/metrics/'+k for k in ('back_m','total_m','graph_front_m','graph_total_m'))
def compare(actual, expected, root=''):
    changes={}
    def visit(a,b,path):
        if type(a)!=type(b): raise ValueError('type '+path)
        if isinstance(a,dict):
            if a.keys()!=b.keys(): raise ValueError('keys '+path)
            for k in a: visit(a[k],b[k],path+'/'+k)
        elif isinstance(a,list):
            if len(a)!=len(b): raise ValueError('length '+path)
            for x,y in zip(a,b): visit(x,y,path+'[]')
        elif type(a)==float:
            if not (math.isfinite(a) and math.isfinite(b)): raise ValueError('finite '+path)
            if a==b: return
            tol=1e-11 if path in DEG else 1e-7 if path in METRE else 0
            if abs(a-b)>tol: raise ValueError(f'{path} {a} != {b}')
            changes[path]=max(changes.get(path,0),abs(a-b))
        elif a!=b: raise ValueError(path)
    visit(actual,expected,root)
    return changes
def subset(x):
    return json.loads(json.dumps({k:x[k] for k in FIELDS},allow_nan=False))

