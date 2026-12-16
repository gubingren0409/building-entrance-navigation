from common import *
def facades(poly,turn):
 edges=[];group=0;last=None
 for i,(a,b) in enumerate(zip(poly.exterior.coords,list(poly.exterior.coords)[1:])):
  if a==b:continue
  ang=math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))
  if last is not None and abs(math.remainder(ang-last,360))>turn:group+=1
  edges.append((group,LineString([a,b]),ang));last=ang
 if edges and abs(math.remainder(edges[0][2]-last,360))<=turn:
  edges=[(0 if j==group else j,e,t) for j,e,t in edges]
 return edges
def infer(scene,q,c,methods):
 objs=scene['objects'];bid=scene['building_id'];poly=shape(objs[bid]['geometry']);ring=poly.exterior
 eps=c['epsilon'];edges=facades(poly,c['turn'])
 roads={k:shape(v['geometry']) for k,v in objs.items() if v['kind']=='walk'}
 guards=[(k,shape(v['geometry'])) for k,v in objs.items() if k!=bid and v['kind'] in ('building','restricted','barrier')]
 surfaces={k:shape(v['geometry']) for k,v in objs.items() if v['kind']=='surface'}
 def facade(p):return sorted(set(i for i,e,_ in edges if e.distance(p)<eps))
 base=dict(sample_id=scene['sample_id'],building_id=bid,source=q.get('source'),purpose='APPROACH_OUTSIDE',access='UNKNOWN',entrance_role='UNKNOWN',uncertainty_m=None,entrance_identity_verified=False,access_verified=False,connection_verified=False,routable=False,crs='EPSG:4326',coordinate_order='lon_lat',missing_evidence=['independent door','authorization','verified graph','uncertainty calibration'],location_mapped=False,candidate_generated=False,coordinate=None,candidate_wall=None,candidate_region=None,geometry_type=None)
 def init(m):return dict(base,method=m,candidate_id=str(q.get('prediction_id'))+'_'+m)
 try:
  if q.get('geometry') is None:raise ValueError('UNKNOWN')
  g=shape(q['geometry'])
  if not (g.geom_type==q['geometry_type'] in ('Point','Polygon') and not g.is_empty and g.is_valid and not g.has_z and q['building_id']==bid and q['sample_id']==scene['sample_id'] and q['purpose']=='APPROACH_OUTSIDE' and q['crs']=='EPSG:26919' and q['source'] in ['SYNTHETIC_CONTROL','SYNTHETIC_PERTURBATION','D0_R1_AI_REPLAY','EXTERNAL_UNVERIFIED','MOCK_GENERATED'] and q['prediction_id'] and all(math.isfinite(x) for x in g.bounds)):raise ValueError('INVALID')
 except Exception as ex:return [dict(init(m),status='UNKNOWN' if str(ex)=='UNKNOWN' else 'REJECTED',conflicts=['missing or invalid input']) for m in methods]
 center=g.centroid;wall=ring.intersection(g);segs=lines(wall)
 rivals=[k for k,h in guards if objs[k]['kind']=='building' and h.intersects(g)]
 base.update(candidate_region=geo(g),candidate_wall=geo(wall),location_mapped=True,wall_m=wall.length,components=[dict(length=x.length,geometry=geo(x)) for x in segs],rivals=rivals)
 def inspect(p):
  rec=dict(xy=list(p.coords[0]),lonlat=ll(p.x,p.y),wall_gap=ring.distance(p),facade=facade(p),supported=g.distance(p)<=eps,inside=poly.contains(p) and ring.distance(p)>eps,conflicts=[])
  if roads:
   k=min(roads,key=lambda k:roads[k].distance(p));b=nearest_points(p,roads[k])[1]
   rec.update(road=k,road_m=p.distance(b),road_xy=b.coords[0],conflicts=check(p,b,k))
  return rec
 def check(p,b,k):
  line=LineString([p,b]) if p.distance(b)>eps else p
  problems=[j for j,h in guards if h.intersects(line)]
  if line.intersection(poly).length>eps and line.difference(ring).intersection(poly).length>eps:problems.append('interior')
  if denied(objs[k]['tags']):problems.append('access/level')
  for j,h in surfaces.items():
   if denied(objs[j]['tags']) and line.intersects(h):problems.append(j)
  return problems
 def unique(seq):
  out=[]
  for x in seq:
   if not any(x.distance(y)<=eps for y in out):out.append(x)
  return out
 def closest(p,gs):
  choices=[nearest_points(p,e)[1] for e in gs]
  return unique(x for x in choices if x.distance(p)<=min(z.distance(p) for z in choices)+eps)
 out=[]
 for m in methods:
  sel=[];support=[];conflicts=[];pairs=[]
  if m=='B0':sel=[center]
  elif m=='B1':sel=closest(center,[e for i,e,t in edges])
  elif m=='B2':sel=[x.interpolate(.5,normalized=True) for x in segs if x.length>=max(y.length for y in segs)-eps]
  elif m=='B3' and roads and segs:
   d=min(wall.distance(h) for h in roads.values())
   for k,h in roads.items():
    for x in segs:
     if x.distance(h)<=d+eps:
      a,b=nearest_points(x,h);sel.append(a);pairs.append(dict(way=k,wall=a.coords[0],road=b.coords[0],gap=a.distance(b)))
  elif m=='B4' and roads:sel=closest(center,list(roads.values()))
  elif m in ('M1','A1') and (segs or g.geom_type=='Point' and not wall.is_empty):
   for k,h in roads.items():
    for j,idx in enumerate((0,-1)):
     meta=objs[k]['ends'][j]
     if meta['degree']!=1 or not meta['safe']:continue
     u=Point(h.coords[idx]);v=Point(h.coords[1 if idx==0 else -2]);L=u.distance(v)
     if L<=eps or u.distance(wall)>c['span']:continue
     dx=(u.x-v.x)/L;dy=(u.y-v.y)/L
     ray=LineString([u,(u.x+c['span']*dx,u.y+c['span']*dy)])
     hit=ring.intersection(ray)
     if m=='A1':ps=closest(u,[e for i,e,t in edges])
     elif u.distance(ring)<eps:ps=[u]
     elif hit.is_empty:ps=[]
     else:ps=[nearest_points(u,hit)[1]]
     if not ps:conflicts.append([k,'no forward intersection']);continue
     for p in ps:
      reasons=check(p,u,k)
      if wall.distance(p)>eps:reasons.append('outside support')
      angles=[abs(math.degrees(math.asin(max(-1,min(1,dx*math.cos(math.radians(t))+dy*math.sin(math.radians(t))))))) for _,e,t in edges if p.distance(e)<=eps]
      if m=='M1' and (not angles or max(angles)>c['angle']):reasons.append('oblique')
      if len(facade(p))!=1:reasons.append('corner')
      ow=objs[k]['tags'].get('oneway:foot')
      if meta['restricted'] or ow in (('yes','1','true') if j==0 else ('-1',)):reasons.append('restricted end')
      if poly.contains(v) or LineString([v,u]).intersection(poly).length>eps:reasons.append('through building')
      if reasons:conflicts.append([k,reasons]);continue
      sel.append(p);support.append(dict(way=k,endpoint=u.coords[0],xy=p.coords[0],gap=u.distance(p),angle_deg=angles,surface=[z for z,h2 in surfaces.items() if h2.distance(p)<eps],shared_geometry=u.distance(p)<eps))
   if rivals:conflicts.append(['multiple buildings',rivals])
  sel=unique(sel)
  status='CANDIDATE_POINT' if len(sel)==1 else 'AMBIGUOUS' if sel else 'REGION_ONLY' if segs else 'REJECTED'
  if m in ('M1','A1'):
   if rivals and segs:status='AMBIGUOUS'
   if not sel:conflicts.append('no supported terminal' if segs else 'no finite wall')
  if m=='B4' and sel:status='ROAD_POINT'
  opts=[inspect(p) for p in sel]
  valid=status in ('CANDIDATE_POINT','ROAD_POINT') and len(sel)==1
  if valid:conflicts+=opts[0]['conflicts']
  out.append(dict(init(m),status=status,candidate_generated=valid and m!='B4',geometry_type='Point' if valid else 'WallSet' if segs else None,coordinate=opts[0]['lonlat'] if valid else None,options=opts,evidence=support,nearest_pairs=pairs,conflicts=conflicts))
 return out
if __name__=='__main__':
 scene,requests,rules,dest,*methods=sys.argv[1:]
 c=get(rules);s=get(scene);assert set(methods)<=set(c['methods'])
 put(dest,[infer(s,q,c,methods or c['methods']) for q in get(requests)])
