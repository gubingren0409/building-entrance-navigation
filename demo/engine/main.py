"""Run from the project root. OSRM replay is read-only."""
from bridge import *
import argparse,time
defaults=dict(scene='U5',start='north',map_view='C1',entrance_source='auto',user_profile='permit_stairs',mode='last_segment',provider='mock',case='historical_box',prediction_file=None,method='A1',door_id=None,purpose='APPROACH_OUTSIDE')
def feature(g,**props):return dict(type='Feature',geometry=g,properties=props)
def fc(features):return dict(type='FeatureCollection',features=features)
def metrics(front,b,mode):
 last=mode=='last_segment'
 a=dict(original_osrm_m=front.get('front_m'),metric_front_m=None,back_m=None,total_m=None,backtrack_m=None,join_gap=None,terminal_error=None)
 if 'T' in front:a['metric_front_m']=LineString(front['xy']).length
 if not b:return a
 arcs=b['arcs'];origin=front['T'] if last else P[front['start']]
 length=sum(math.dist(*x['xy']) for x in arcs)
 assert abs(length-b['cost'])<EPS
 for e,f in zip(arcs,arcs[1:]):assert e['xy'][1]==f['xy'][0]
 join=math.dist(origin,arcs[0]['xy'][0] if arcs else b['actual_end'])
 assert join<EPS and b['end_delta']<EPS
 reverse=0
 if last:
  ids=front['ids'];prior=set(zip(ids,ids[1:]))
  # Same-graph comparison uses the annotated native vertices, not rounded OSRM display geometry.
  graph_front=LineString([P[i] for i in ids[:-1]]+[b['alignment']['projection'],front['T']]).length
  a.update(graph_front_m=graph_front,graph_total_m=graph_front+length)
  for e in arcs:
   if (e['v'],e['u']) in prior or e['u']=='projected_T' and e['v']==ids[-2]:reverse+=e['weight']
 a.update(back_m=length if last else None,direct_m=None if last else length,total_m=length+(a['metric_front_m'] if last else 0),backtrack_m=reverse,join_gap=join,terminal_error=b['end_delta'],native_m=sum(e['weight'] for e in arcs if e['kind']=='NATIVE'),alignment_m=sum(e['weight'] for e in arcs if e['kind']=='SERIALIZATION_ALIGNMENT'),supported_m=sum(e['weight'] for e in arcs if e['kind']=='SUPPORTED_CONNECTOR'),estimated_gap_before=math.dist(origin,b['input']),cost_m=b['cost'])
 return a
def run(params,out=None):
 has_file=params.get('prediction_file') is not None
 provider_name=params.get('provider','file' if has_file else 'mock')
 r=dict(defaults,**params)
 r['provider']=provider_name
 if isinstance(r['prediction_file'],Path):r['prediction_file']=str(r['prediction_file'])
 scene=r['scene'];view=r['map_view'];user=r['user_profile'];mode=r['mode']
 if scene not in index or view not in ('C1','C2','D1'):raise ValueError('SCENE_OR_VIEW')
 key=version(scene,view,user)
 front=original(scene,r['start'])
 doors=registry(scene) if view=='D1' else []
 requested=r['entrance_source'];branch=('registered' if doors else 'predicted') if requested=='auto' else requested
 doc=None;rows=[];selected=None;error=None;source='OSM_REFERENCE';raw_hash=None
 def decide():
  nonlocal rows,selected,error,source,doc,raw_hash
  if has_file or provider_name!='mock' or requested not in ('auto','registered','predicted'):
   source='NONE'
   if has_file and (r['door_id'] is not None or branch=='registered'):
    error='FILE_WITH_ID_OR_REGISTERED_BRANCH'
    return 'ID_COORDINATE_CONFLICT'
   if provider_name!='file' or not has_file or not isinstance(r['prediction_file'],str) or not r['prediction_file'].strip() or branch!='predicted':
    error='INVALID_PROVIDER_OR_FILE_COMBINATION'
    return 'INVALID_INPUT'
  if r['door_id'] and (branch!='registered' or r['prediction_file']):return 'ID_COORDINATE_CONFLICT'
  if branch=='registered':
   if r['prediction_file']:return 'ID_COORDINATE_CONFLICT'
   for d in doors:
    if not r['door_id'] or r['door_id']==d['id']:
     rows.append(dict(raw=dict(prediction_id=d['id'],level=int(d['tags'].get('level','0'))),target=d['xy'],semantic='door_point',status='CANDIDATE_POINT',tags=d['tags']))
   if not rows:return 'NO_REGISTERED_TARGET'
  else:
   source='EXTERNAL_UNVERIFIED' if r['provider']=='file' else 'MOCK_GENERATED'
   try:
    provider=FilePredictionProvider() if r['provider']=='file' else MockPredictionProvider()
    if r['provider']=='file':
     payload=Path(r['prediction_file']).read_bytes()
     raw_hash=hashlib.sha256(payload).hexdigest()
     doc,source=provider.load(r,payload)
    else:doc,source=provider.load(r)
    rows=spatial(doc,scene,view,r['method'],source)
   except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError,OSError,RecursionError) as ex:
    error=str(ex)[:200]
    try:json.dumps(doc,allow_nan=False)
    except ValueError:doc=None
    return 'INVALID_INPUT'
   if not rows:return 'UNKNOWN' if doc.get('status')=='UNKNOWN' else 'NO_PREDICTION'
  if user!='permit_stairs' or r['purpose']!='APPROACH_OUTSIDE':
   error='PERMIT_STAIRS_AND_OUTSIDE_ONLY'
   return 'UNKNOWN' if user=='unknown_profile' else 'ACCESS_DENIED'
  valid=[];statuses=[]
  for row in rows:
   if 'target' not in row:
    statuses.append(row['status']);continue
   hit=solve(key,front,mode,row['target'],row['semantic'],row['raw'].get('level',0))
   row['binding']=hit;statuses.append(hit['status'])
   if hit['status']=='BOUND':
    match=next((p for p in valid if math.dist(p['input'],hit['input'])<EPS and p['semantic']==hit['semantic']),None)
    if match:row['duplicate_of']=match['prediction_id']
    else:
     hit['prediction_id']=row['raw']['prediction_id'];valid.append(hit)
  if not valid:
   return next((s for s in ['ACCESS_DENIED','AMBIGUOUS','REGION_ONLY','UNKNOWN_CONNECTION','UNREACHABLE','INVALID_TARGET','REJECTED'] if s in statuses),'NO_PREDICTION')
  valid.sort(key=lambda p:p['cost'])
  if len(valid)>1 and (valid[1]['cost']-valid[0]['cost']<EPS or len(set(x['semantic'] for x in valid))>1):return 'AMBIGUOUS'
  selected=valid[0]
  return 'ZERO' if selected['cost']==0 else 'CONTROLLED_DEMO'
 status=decide()
 stats=metrics(front,selected,mode)
 decision=dict(status=status,detail=error,branch=branch,source=source,profile=user,building_access=tags(ways[int(index[scene]['building'][4:])]).get('access'),registered=doors,formal_navigation=False,selected=selected and selected['input'],permission='controlled permit only' if user=='permit_stairs' else 'not established',front_status=front['status'])
 info=None if status=='INVALID_INPUT' else binding(scene,doc['image_id']) if doc else index[scene]
 result=dict(request=r,decision=decision,metrics=stats,front=front,original=doc,candidates=rows,attachment=selected,external_sha=raw_hash,simulation=None if source=='EXTERNAL_UNVERIFIED' else source!='OSM_REFERENCE',cache_key=key,crs='EPSG:26919',image_binding=info,real_cv_verified=False)
 if out:write_run(Path(out),result)
 return result
def write_run(out,z):
 out.mkdir(parents=True,exist_ok=False)
 front=z['front'];b=z['attachment'];last=z['request']['mode']=='last_segment'
 orig=[feature(dict(type='LineString',coordinates=front['coords']),kind='OSRM')] if 'coords' in front else []
 spatial_features=[]
 for row in z['candidates']:
  for kind,g in [('prediction',row.get('wgs84')),('wall',row.get('wall')),('target',geo(Point(row['target'])) if row.get('target') else None)]:
   if g:spatial_features.append(feature(g,kind=kind,id=row['raw']['prediction_id']))
 lines=[]
 if b:
  for j,e in enumerate(b['arcs']):
   pts=[ll(*p) for p in e['xy']]
   if j==0 and last:pts[0]=front['coords'][-1]
   lines.append(feature(dict(type='LineString',coordinates=pts),kind=e['kind'],way=e['way'],cost=e['weight']))
 for k,val in [('request',z['request']),('normalized_prediction',z['candidates']),('entrance_decision',z['decision']),('attachment',b),('metrics',z['metrics']),('result',z)]:put(out/(k+'.json'),val)
 for k,fs in [('spatial_candidates',spatial_features),('original_route',orig),('supplemental_route',lines if last else []),('complete_route',((orig if last else [])+lines) if b else [])]:put(out/(k+'.geojson'),fc(fs))
 (out/'run.log').write_text(json.dumps(z['decision'],ensure_ascii=False),encoding='utf8')
if __name__=='__main__':
 ap=argparse.ArgumentParser()
 choices=dict(scene=list(index),start=['north','east','west'],map_view=['D1','C1','C2'],entrance_source=['registered','predicted','auto'],method=get('masked/rules.json')['methods'],provider=['mock','file'],user_profile=['permit_stairs','ordinary_visitor','step_free','unknown_profile'],mode=['last_segment','direct_to_entrance'])
 for name in defaults:ap.add_argument('--'+name.replace('_','-'),default=argparse.SUPPRESS,choices=choices.get(name))
 ap.add_argument('--out',default='runs/'+str(time.time_ns()))
 args=vars(ap.parse_args());out=args.pop('out')
 z=run(args,out);print(out,z['decision']['status'],z['metrics'])
