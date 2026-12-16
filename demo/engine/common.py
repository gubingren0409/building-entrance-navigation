import json,math,hashlib,sys
from pathlib import Path
from collections import Counter,defaultdict
from shapely.geometry import Point,Polygon,LineString,mapping,shape,box
from shapely.ops import transform,nearest_points,linemerge,unary_union
from pyproj import Transformer
def get(p):return json.loads(Path(p).read_bytes())
def put(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(v,ensure_ascii=False,allow_nan=False,sort_keys=True),encoding='utf8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
ll=Transformer.from_crs(26919,4326,always_xy=True).transform
xy=Transformer.from_crs(4326,26919,always_xy=True).transform
def geo(g):return mapping(transform(ll,g)) if g is not None and not g.is_empty else None
def parts(g):
 if not g.is_empty:
  if hasattr(g,'geoms'):
   for x in g.geoms:yield from parts(x)
  else:yield g
def lines(g):
 a=[x for x in parts(g) if x.length>0]
 return list(parts(linemerge(a))) if a else []
def denied(t):return t.get('foot',t.get('access')) in ('private','no','permit','customers') or any(str(t.get(k,'0'))!='0' for k in ('level','layer'))
