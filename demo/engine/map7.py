"""Map external observations without consulting a reference answer or snapping them to a door."""
from bind import *
import math,argparse
from shapely.geometry import Point,Polygon,LineString,mapping
from shapely.ops import transform,nearest_points
from pyproj import Transformer,proj_version_str
from functools import lru_cache
def require(ok,msg):
 if not ok:raise ValueError(msg)
def vector(a,n):
 require(isinstance(a,list) and len(a)==n and all(type(v) in (float,int) and math.isfinite(v) for v in a),'INVALID_NUMBERS')
 return a
def decode(r):
 from fractions import Fraction
 W,H=r['size_wh'];point=r['kind']=='point'
 require(point or r['kind']=='bbox_xyxy','BAD_KIND')
 v=vector(r['values'],2 if point else 4)
 if not point:require(v[0]<v[2] and v[1]<v[3],'REVERSED_BOX')
 frame=r['frame'];conv=r['pixel_convention']
 require(frame in ['original','model','model_normalized'],'FRAME')
 require(conv=='edge_xy' or (conv=='index_center' and point and frame!='model_normalized' and all(int(t)==t for t in v)),'CONVENTION')
 if frame=='original':
  require(not r.get('transform'),'DOUBLE_TRANSFORM')
  tr=dict(scale_xy=[1,1],input_wh=[W,H],pad_left_top=[0,0])
 else:
  tr=r.get('transform');require(isinstance(tr,dict),'MISSING_TRANSFORM')
 require(not set(tr)-{'scale_xy','input_wh','pad_left_top','crop_xywh'},'UNSUPPORTED_TRANSFORM')
 size=vector(tr.get('input_wh'),2);scale=vector(tr.get('scale_xy'),2);pad=vector(tr.get('pad_left_top'),2)
 crop=vector(tr.get('crop_xywh',[0,0,W,H]),4)
 require(min(crop[:2]+pad)>=0 and min(crop[2:]+size+scale)>0 and all(int(t)==t for t in size),'BAD_TRANSFORM')
 require(all(crop[i]+crop[i+2]<=[W,H][i] and pad[i]+scale[i]*crop[i+2]<=size[i]+1e-9 for i in range(2)),'INVALID_CROP')
 edge=[z*size[i%2] if frame=='model_normalized' else z+(.5 if conv=='index_center' else 0) for i,z in enumerate(v)]
 require(all(0<=z<=size[i%2] for i,z in enumerate(edge)),'OUTSIDE_FRAME')
 if frame=='model_normalized':require(all(0<=z<=1 for z in v),'OUTSIDE_FRAME')
 orig=[(z-pad[i%2])/scale[i%2]+crop[i%2] for i,z in enumerate(edge)]
 # Compute the declared decimal content edges exactly, rounding just once
 # into the caller's coordinate system. No tolerance band in padding.
 if frame!='original':
  def exact(x):return Fraction(str(x))
  for i in range(2):
   divisor=exact(size[i]) if frame=='model_normalized' else 1
   left=exact(pad[i])
   span=exact(scale[i])*exact(crop[i+2])
   # Recognize an integer output size encoded by its binary64 resize ratio.
   # Compare metadata only. Never round or relax the observed coordinate.
   count=round(span)
   if (0<count<=2**31-1 and 0<crop[i+2]<=2**31-1
       and int(crop[i+2])==crop[i+2] and scale[i]==count/int(crop[i+2])):
    span=Fraction(count)
   right=left+span
   lo,hi=float(left/divisor),float(right/divisor)
   require(lo<hi,'UNRESOLVABLE_CONTENT')
   for k in range(i,len(v),2):
    raw=v[k] if frame=='model_normalized' else edge[k]
    require(lo<=raw<=hi,'IN_PADDING')
    if raw==lo:orig[k]=crop[i]
    elif raw==hi:orig[k]=crop[i]+crop[i+2]
 require(all(crop[i%2]<=z<=crop[i%2]+crop[2+i%2] for i,z in enumerate(orig)),'IN_PADDING')
 if not point:require(orig[0]<orig[2] and orig[1]<orig[3],'DEGENERATE_BOX')
 return dict(edge=edge,original=orig,crop=crop,scale=scale,pad=pad)
def path(s):return index['scenes'][s]
def xyfn(g):
 x,a,b,y,c,d=g;det=a*d-b*c
 require(det!=0,'SINGULAR')
 return (lambda i,j:(x+a*i+b*j,y+c*i+d*j)),(lambda u,v:((d*(u-x)-b*(v-y))/det,(a*(v-y)-c*(u-x))/det))
def rect(v):
 l,t,r,b=v;return [(l,t),(r,t),(r,b),(l,b)]
def op(tr):
 x=tr.get_last_used_operation()
 return dict(description=x.description,pipeline=x.definition,accuracy_m=x.accuracy)
def gap(a,b):
 if a.is_empty:return None
 x,y=nearest_points(a,b)
 return dict(m=x.distance(y),from_xy=x.coords[0],road_xy=y.coords[0],diagnostic_only=True)
def shape_record(g,inv,ll):
 return dict(metric=mapping(g),pixel=mapping(transform(inv,g)),wgs84=mapping(transform(ll,g)))
@lru_cache(None)
def scene(s,images):
 a=path(s);gridinfo=get('data/grids.json')[s]
 if images:require(grid(Path(images),s)==gridinfo,'GRID_CHANGED')
 require((gridinfo['image'],gridinfo['building'],gridinfo['size'],gridinfo['gt'],gridinfo['crs'])==(a['image_id'],a['building'],a['size_wh'],a['gdal_geo_transform'],a['crs']),'GRID_BINDING')
 f,inv=xyfn(gridinfo['gt']);extent=Polygon([f(*v) for v in rect([0,0,*a['size_wh']])])
 project=Transformer.from_crs(4326,a['crs'],always_xy=True);back=Transformer.from_crs(a['crs'],4326,always_xy=True)
 raw=Path('data/U_osm.json').read_bytes();require(h(raw)==index['osm']['sha256'],'MAP_HASH')
 el=json.loads(raw)['elements'];nodes={n['id']:n for n in el if n['type']=='node'}
 pts={n:project.transform(r['lon'],r['lat']) for n,r in nodes.items()}
 ways={'way/'+str(z['id']):z for z in el if z['type']=='way'}
 item=ways[a['building']];ids=item['nodes']
 require(ids[0]==ids[-1] and 'building' in item['tags'],'OUTLINE')
 poly=Polygon([pts[n] for n in ids]);require(poly.is_valid and extent.covers(poly),'COVERAGE')
 objects=[];roads=[];doors=[];shared=[];incomplete=[]
 def add(k,id,t,g,**extra):
  objects.append(dict(type=k,id=id,tags=t,**shape_record(g,inv,back.transform),**extra))
 add('target',a['building'],item['tags'],poly)
 for name,w in ways.items():
  if name==a['building']:continue
  t=w.get('tags',{});ns=w['nodes']
  walk=t.get('highway') in ('footway','pedestrian','steps','path')
  if walk and set(ns)&set(ids):shared.append(dict(id=name,nodes=sorted(set(ns)&set(ids))))
  if not walk and not ('building' in t and ns[0]==ns[-1]):continue
  if any(n not in pts for n in ns):incomplete.append(name);continue
  z=[pts[n] for n in ns];g=LineString(z) if walk else Polygon(z)
  if not g.intersects(extent):continue
  add('walk' if walk else 'neighbor',name,t,g)
  if walk:roads.append((name,t,g))
 for n,row in nodes.items():
  t=row.get('tags',{})
  if not ('entrance' in t or 'door' in t):continue
  pt=Point(pts[n]);dist=poly.exterior.distance(pt)
  if n not in ids and dist>20:continue
  add('door','node/'+str(n),t,pt,on_ring=n in ids,distance_to_ring=dist)
  doors.append(objects[-1])
 gates=[z for z in doors if z['on_ring'] and z['tags'].get('entrance') not in (None,'no')]
 catalog=dict(scene=s,building=a['building'],image=a,crs=gridinfo['crs'],verified_images=bool(images),coverage=True,objects=objects,
  search_m=20,shared_walk_nodes=shared,incomplete_ways=incomplete,ring_entrances=len(gates),map_first='REVIEW_ACCESS' if gates else 'MISSING_RING_ENTRANCE',routing=False,
  operation=dict(proj=proj_version_str,forward=op(project),inverse=op(back)))
 return catalog,f,inv,poly,roads,doors,back,project
def mapone(r,images=None,replay=False):
 z=dict(original_input=r,navigable=False,door_proven=False,access='UNKNOWN',location_mapped=False)
 try:
  require(isinstance(r,dict),'RECORD')
  s=next((k for k,a in index['scenes'].items() if a['building']==r.get('building_id')),None)
  require(s is not None,'UNKNOWN_BUILDING')
  a=path(s)
  for k,l in [('image_id','image_id'),('size_wh','size_wh'),('image_sha256','png_sha256')]:require(r.get(k)==a[l],'MISMATCH_'+k)
  require(r.get('source') in ('SYNTHETIC','D0_R1_AI_REPLAY'),'SOURCE')
  cat,f,inv,poly,roads,doors,ll,proj=scene(s,images)
  z.update(scene=s,map_first=cat['map_first'],crs=a['crs'],image_verification='LIVE_RGB' if images else 'VERIFIED_METADATA_ONLY')
  if r['kind']=='unknown':
   require(r.get('values')==[],'UNKNOWN_HAS_COORDINATES')
   return dict(z,status='UNKNOWN')
  if r['source']=='D0_R1_AI_REPLAY' and not replay:return dict(z,status='REPLAY_FLAG_REQUIRED')
  tr=decode(r);v=tr['original'];coords=[v] if len(v)==2 else rect(v)
  xy=[f(*q) for q in coords];geom=Point(xy[0]) if len(v)==2 else Polygon(xy)
  wall=poly.exterior.intersection(geom)
  rec=lambda g:shape_record(g,inv,ll.transform)
  rel=[dict(id=n,tags=t,region=gap(geom,g),wall=gap(wall,g)) for n,t,g in roads]
  rel.sort(key=lambda u:u['region']['m'])
  # Door overlay follows coordinate computation. No fitted adjustment.
  hits=[q['id'] for q in doors if geom.covers(Point(q['metric']['coordinates']))]
  return dict(z,status='MAPPED',location_mapped=True,meaning='REGION_ONLY' if len(v)==4 else 'GEOMETRY_ONLY',
    transform=tr,candidate=rec(geom),wall=None if wall.is_empty else rec(wall),wall_length=wall.length,
    contact='NONE' if wall.is_empty else 'POINT_TOUCH' if wall.length==0 else wall.geom_type,
    area_m2=geom.area,distance_to_ring=geom.distance(poly.exterior),intersects_building=geom.intersects(poly),
    roads=rel,overlay_hits=hits,affine_error_px=max(math.dist(q,inv(*p)) for q,p in zip(coords,xy)),
    roundtrip_px=max(math.dist(q,inv(*proj.transform(*ll.transform(*p)))) for q,p in zip(coords,xy)))
 except (ValueError,TypeError,KeyError,OverflowError) as exc:
  try:json.dumps(r,allow_nan=False)
  except ValueError:z['original_input']=json.dumps(r,ensure_ascii=False)
  return dict(z,status='REJECTED',reason=str(exc))
def feature(q,props):return dict(type='Feature',geometry=q['wgs84'],properties=props)
def run(records,out,images,replay):
 out=Path(out);out.mkdir(parents=True,exist_ok=False)
 if isinstance(records,dict):records=[records]
 for s in index['scenes']:
  if not any(isinstance(r,dict) and r.get('building_id')==path(s)['building'] for r in records):continue
  cat=scene(s,images)[0];put(out/(s+'.json'),cat)
  put(out/(s+'.geojson'),dict(type='FeatureCollection',features=[feature(q,dict(kind=q['type'],id=q['id'],tags=q['tags'])) for q in cat['objects']]))
 results=[mapone(r,images,replay) for r in records]
 feats=[]
 for i,z in enumerate(results):
  print(i,z['status'],z.get('reason',''),z.get('wall_length',''),z.get('overlay_hits',''))
  for k in ['candidate','wall']:
   if z.get(k):feats.append(feature(z[k],dict(index=i,case=records[i].get('case'),kind=k,building=records[i]['building_id'],source=records[i]['source'],navigable=False)))
 put(out/'results.json',results);put(out/'candidates.geojson',dict(type='FeatureCollection',features=feats))
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('input');ap.add_argument('out');ap.add_argument('--images');ap.add_argument('--replay',action='store_true')
 opt=ap.parse_args();run(get(opt.input),opt.out,opt.images,opt.replay)

