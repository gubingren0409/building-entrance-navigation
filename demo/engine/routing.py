"""Local metric routing. Each query works on a private augmented graph."""
from common import *
import networkx as nx
from functools import lru_cache
from route_end import inspect,path_for
from shapely.strtree import STRtree
from shapely.geometry import MultiPoint
from shapely import prepare
EPS=1e-7
LIMIT=1.6
manifest=get('manifest.json')
for filename,digest in manifest.items():
 if sha(filename)!=digest:raise ValueError('RESOURCE_CHANGED '+filename)
raw=get('data/U_osm.json')['elements']
nodes,ways=[{e['id']:e for e in raw if e['type']==t} for t in ('node','way')]
P={i:xy(e['lon'],e['lat']) for i,e in nodes.items()}
def tags(e):return e.get('tags',{})
def registry(scene):
 bid=get('task/inputs/index.json')['scenes'][scene]['building']
 w=ways[int(bid.split('/')[1])]
 return [dict(id='node/'+str(i),xy=P[i],tags=tags(nodes[i])) for i in w['nodes'][:-1] if tags(nodes[i]).get('entrance')]
def viewdata(scene,view):return get('masked/'+('U4' if scene=='U4' else 'C2' if view=='C2' else 'C1')+'.json')
def version(scene,view,user):
 return (scene,manifest['data/U_osm.json'],'EPSG:26919',view,user,LIMIT,sha('routing.py'),manifest['data/results/'+view+'_graph.json'])
@lru_cache(maxsize=16)
def network(key):
 scene,_,_,view,user,*_=key
 g=nx.MultiDiGraph()
 for u,v,d in get('data/results/'+view+'_graph.json'):
  t=tags(ways[d['way']])
  if user=='step_free' and (t.get('highway')=='steps' or t.get('wheelchair')=='no'):continue
  assert math.isclose(math.dist(P[u],P[v]),d['weight'],abs_tol=EPS)
  g.add_edge(u,v,**d)
 local=viewdata(scene,view);objs=local['objects'];bid=local['building_id']
 poly=shape(objs[bid]['geometry'])
 guards=[];surfaces=[]
 for k,v in objs.items():
  if k==bid:continue
  h=shape(v['geometry'])
  if v['kind'] in ('building','barrier','restricted') or denied(v['tags']):guards.append((k,h))
  elif v['kind']=='surface':surfaces.append((k,h,v['tags']))
 for i,w in ways.items():
  ids=w['nodes'];t=tags(w)
  if len(ids)>3 and ids[0]==ids[-1] and (t.get('access') in ('no','private','customers') or 'building' in t) and 'way/'+str(i)!=bid:
   h=Polygon([P[n] for n in ids])
   if h.is_valid and poly.distance(h)<60:guards.append(('way/'+str(i),h))
 edges=list(g.edges(keys=True))
 segments=[LineString([P[u],P[v]]) for u,v,_ in edges]
 return nx.freeze(g),poly,guards,surfaces,edges,segments,STRtree(segments)
def clear(line,poly,guards):
 if any(h.intersects(line) for _,h in guards):return False
 return line.intersection(poly.buffer(-EPS)).is_empty
def original(scene,start):
 code=scene+dict(north='N',west='W',east='E')[start]
 q=next((q for q in get('data/plan.json') if q['case']==code),None)
 if not q:return dict(status='NO_REQUEST')
 name='data/osrm/'+code
 req=get(name+'_request.json');doc=get(name+'.json')
 if req['case']!=q or req['raw']!=sha(name+'.json') or req['path']!=path_for(q)+'&annotations=nodes':raise ValueError('OSRM_BINDING')
 r=dict(request=req,request_sha=sha(name+'_request.json'),status=doc['code'],start=q['start'],requested=q['s_lonlat'],map_sha=manifest['data/U.osm'])
 if doc['code']!='Ok':return r
 info=inspect(q,doc);rt=doc['routes'][0]
 if info['status']!='ENDPOINTS_AGREE':raise ValueError('OSRM_MISMATCH')
 coords=rt['geometry']['coordinates']
 r.update(waypoints=doc['waypoints'],coords=coords,xy=[xy(*p) for p in coords],T=xy(*coords[-1]),front_m=rt['distance'],ids=rt['legs'][0]['annotation']['nodes'])
 return r
def split(g,u,v,k,node,point,positions):
 """Replace one directed arc, preserving parallel alternatives and its unit cost."""
 d=dict(g[u][v][k]);a,b=positions[u],positions[v]
 l=math.dist(a,b)
 if l<=EPS or abs(math.dist(a,point)+math.dist(point,b)-l)>EPS:raise ValueError('NOT_ON_EDGE')
 g.remove_edge(u,v,k);positions[node]=point
 for i,j in [(u,node),(node,v)]:
  length=math.dist(positions[i],positions[j])
  g.add_edge(i,j,**dict(d,weight=d['weight']*length/l))
def addcut(g,positions,u,v,q,node):
 for n in (u,v):
  if math.dist(q,positions[n])<EPS:return n
 # Only split arcs of this physical segment, one key at a time.
 for a,b in [(u,v),(v,u)]:
  for k in list(g.get_edge_data(a,b,default={})):split(g,a,b,k,node,q,positions)
 return node
def bind_t(g,pos,front,poly,guards):
 u,v=front['ids'][-2:];t=front['T']
 if not g.has_edge(u,v) or math.dist(P[u],front['xy'][-2])>.10:raise ValueError('UNPROVEN_START_EDGE')
 line=LineString([P[u],P[v]]);q=nearest_points(Point(t),line)[1].coords[0]
 gap=math.dist(t,q)
 if gap>.10 or not clear(LineString([t,q]),poly,guards):raise ValueError('START_CONFLICT')
 n=addcut(g,pos,u,v,q,'projected_T');pos['T']=t
 g.add_edge('T',n,weight=gap,way=None,kind='SERIALIZATION_ALIGNMENT')
 return dict(edge=[u,v],point=t,projection=q,length=gap)
def choose_support(link,surfaces,road):
 for i,h,t in surfaces:
  if denied(t) or t.get('area:highway') not in ('pedestrian','footway','steps','path'):continue
  if (t.get('area:highway')=='steps')!=(road.get('highway')=='steps'):continue
  if h.buffer(EPS).covers(link):return i
 return None
def solve(key,front,mode,target,semantic,level=0):
 base,poly,guards,surfaces,edges,segments,tree=network(key)
 point=Point(target);gap=point.distance(poly.exterior)
 out=dict(input=target,semantic=semantic,wall_m=gap,attempts=[],status='UNKNOWN_CONNECTION')
 def reject(status,why):return dict(out,status=status,reason=why)
 if key[4]!='permit_stairs' or level!=0:return reject('ACCESS_DENIED','PROFILE_OR_LEVEL')
 if any(math.dist(target,d['xy'])<=EPS and (d['tags'].get('access') in ('private','no') or str(d['tags'].get('level',0))!='0' or d['tags'].get('entrance') in ['exit','service','emergency']) for d in registry(key[0])):return reject('ACCESS_DENIED','RESTRICTED_DOOR')
 if gap>EPS and poly.contains(point):return reject('INVALID_TARGET','BUILDING_INTERIOR')
 if gap>30 or any(h.distance(point)<EPS for i,h in guards):return reject('INVALID_TARGET','BARRIER_OR_WRONG_BUILDING')
 if semantic=='door_point' and gap>EPS:return reject('UNKNOWN_CONNECTION','DOOR_OFF_WALL_NO_SNAP')
 if semantic not in ('approach_point','door_point'):return reject('REGION_ONLY','NO_POINT_AUTHORITY')
 near=tree.query(point.buffer(LIMIT+EPS));options={}
 out['nearest_m']=point.distance(segments[int(tree.nearest(point))])
 for idx in sorted(map(int,near)):
  u,v,k=edges[idx];q=nearest_points(point,segments[idx])[1].coords[0];d=point.distance(Point(q))
  if d>LIMIT+1e-9:continue
  pair=tuple(sorted([u,v]));way=base[u][v][k]['way']
  node=next((n for n in pair if math.dist(P[n],q)<EPS),None)
  kind='EXACT_VERTEX' if node!=None else 'EDGE_SPLIT'
  surface=None
  if d>EPS:
   link=LineString([q,target]);kind='SUPPORTED_CONNECTOR'
   surface=choose_support(link,surfaces,tags(ways[way]))
   if not surface or not clear(link,poly,guards) or any(link.intersection(segments[int(j)]).length>EPS for j in near):
    out['attempts'].append([way,'NO_SURFACE_OR_BLOCKED']);continue
  options[(node or pair,way)]=(d,u,v,q,kind,way,surface)
 if not options:return reject('UNKNOWN_CONNECTION','NO_SUPPORTED_ATTACHMENT')
 if mode=='last_segment' and front['status']!='Ok':return reject('UNREACHABLE','NO_OSRM')
 if 'start' not in front:return reject('UNREACHABLE','NO_START')
 # Prioritise zero-gap matches, falling back only if directed paths fail.
 best=None
 for d,u,v,q,kind,way,surface in sorted(options.values()):
  if best and d>EPS and best['gap']<=EPS:break
  g=nx.MultiDiGraph(base);pos=P.copy()
  start=front['start'];alignment=None
  if mode=='last_segment':
   try:alignment=bind_t(g,pos,front,poly,guards)
   except ValueError as err:return reject('UNREACHABLE',str(err))
   start='T'
   if {u,v}==set(alignment['edge']) and 'projected_T' in g:
    for x,y in [(u,'projected_T'),('projected_T',v)]:
     if LineString([pos[x],pos[y]]).distance(Point(q))<EPS:u,v=x,y;break
  n=addcut(g,pos,u,v,q,'projection')
  if d>EPS:
   pos['external']=target;g.add_edge(n,'external',weight=d,way=surface,kind=kind);n='external'
  try:path=nx.shortest_path(g,start,n,weight='weight')
  except (nx.NetworkXNoPath,nx.NodeNotFound):out['attempts'].append([way,'NO_DIRECTED_PATH']);continue
  arcs=[]
  for x,y in zip(path,path[1:]):
   edge=min(g[x][y].values(),key=lambda e:e['weight'])
   arcs.append(dict(u=x,v=y,xy=[pos[x],pos[y]],kind=edge.get('kind','NATIVE'),**{k:edge[k] for k in ('way','weight')}))
  total=sum(e['weight'] for e in arcs)
  if best and total>=best['cost']:continue
  best=dict(status='BOUND',kind=kind,projection=q,gap=d,surface=surface,road=way,alignment=alignment,nodes=path,arcs=arcs,cost=total,search_target=n,actual_end=pos[n],end_delta=math.dist(pos[n],target))
 return dict(out,**best) if best else reject('UNREACHABLE','DIRECTION_OR_COMPONENT')
