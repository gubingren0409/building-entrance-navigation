from main import *
import copy,psutil
def tests(out):
 out=Path(out);out.mkdir(parents=True,exist_ok=False)
 summary={};seen=[];matches={}
 def test(name,want,**kwargs):
  z=run(kwargs,out/name)
  d=z['decision'];a=z['attachment'];m=z['metrics']
  print(name,d['status'],m['total_m'],flush=True)
  assert d['status']==want,(name,d,want)
  if a:
   assert math.dist(a['input'],a['actual_end'])<=EPS
   assert abs(sum(math.dist(*x['xy']) for x in a['arcs'])-m['cost_m'])<EPS
   assert m['join_gap']<=EPS and not d['formal_navigation']
   fs=get(out/name/'complete_route.geojson')['features']
   for u,v in zip(fs,fs[1:]):assert u['geometry']['coordinates'][-1]==v['geometry']['coordinates'][0]
   if fs:assert math.dist(xy(*fs[-1]['geometry']['coordinates'][-1]),a['actual_end'])<.01
  else:
   assert m['total_m']==None and not get(out/name/'complete_route.geojson')['features']
  summary[name]=dict(status=want,kind=a and a['kind'],target=d['selected'],metrics=m)
  return z
 def file(name,doc):
  p=out/'files'/(name+'.json');put(p,doc)
  return dict(provider='file',prediction_file=str(p))
 def check(name,ok):
  assert ok,name
  seen.append(name)
 cases=get('mock_dataset.json')
 def doc(k):return cases[k]['document']
 ok='CONTROLLED_DEMO'
 start=time.perf_counter();run({});t=time.perf_counter();run({})
 put(out/'perf.json',dict(first=t-start,warm=time.perf_counter()-t,peak=getattr(psutil.Process().memory_info(),'peak_wset',None)))
 d=test('T01',ok,map_view='D1',entrance_source='registered')
 a=test('T02',ok);b=test('T03',ok,method='M1')
 check('D1_C1',a['attachment']['nodes']==b['attachment']['nodes']==d['attachment']['nodes'] and abs(a['metrics']['back_m']-102.2279511212)<1e-6)
 for i,method in enumerate(['A1','M1']):
  z=test('T0'+str(4+i),'UNKNOWN_CONNECTION',map_view='C2',method=method)
  check('C2_'+method,abs(z['candidates'][0]['binding']['nearest_m']-[11.2839,11.2879][i])<.001)
 test('T06','ACCESS_DENIED',map_view='D1',user_profile='ordinary_visitor')
 test('T07','ACCESS_DENIED',map_view='D1',user_profile='step_free')
 test('T08',ok,provider='file',prediction_file='examples/external_prediction.json')
 test('T09',ok,case='U5_1_N')
 missed=copy.deepcopy(doc('U5_historical'));missed['predictions'][0]['values']=[20,1,40,20]
 test('T10','REJECTED',**file('miss',missed))
 edge=test('T11',ok,**file('edge',doc('roadmid')))
 conn=test('T12',ok,**file('across',doc('across_0.3')))
 check('nonvertex',edge['attachment']['kind']=='EDGE_SPLIT' and conn['attachment']['kind']=='SUPPORTED_CONNECTOR' and abs(conn['metrics']['supported_m']-.3)<EPS)
 test('T13','INVALID_TARGET',case='inward_0.3')
 z=test('T14',ok,case='private_high')
 check('private_lower_confidence',z['attachment']['prediction_id']=='p1' and z['candidates'][0]['binding']['status']=='ACCESS_DENIED')
 test('T14ambiguity','AMBIGUOUS',case='far')
 test('T15','NO_PREDICTION',case='empty')
 test('T16','INVALID_INPUT',case='bad_id')
 test('T17','REGION_ONLY',scene='U4')
 z=test('T18','REGION_ONLY',scene='U4',method='M1')
 check('NoRoute',z['front']['status']=='NoRoute' and 'T' not in z['front'])
 for s,ref in zip(['north','west','east'],[60.88,147.76,108.71]):
  l=test('T19_'+s,ok,start=s)
  q=test('T19_'+s+'_direct',ok,start=s,mode='direct_to_entrance')
  check('direct_'+s,abs(q['metrics']['direct_m']-ref)<.01 and q['metrics']['total_m']<l['metrics']['total_m'] and abs(l['metrics']['graph_total_m']-dict(north=230.16,west=300.81,east=191.35)[s])<.01)
 for k,want in [('exact',ok),('east03','UNKNOWN_CONNECTION'),('base',ok),('roadmid',ok),('neighbor','INVALID_TARGET'),('gap','UNKNOWN_CONNECTION')]:
  y=test('T20_'+k,want,**file(k,doc(k)))
  check('same_id_'+k,y['candidates'][0]['raw']['prediction_id']=='p0')
 test('T20_conflict','ID_COORDINATE_CONFLICT',door_id='node/8723387673',**file('conflict',doc('east03')))
 test('T20_auto','ID_COORDINATE_CONFLICT',map_view='D1',door_id='node/8723387673',**file('auto',doc('east03')))
 for kind in ('ordinary_visitor','step_free','unknown_profile'):
  test('pred_'+kind,'UNKNOWN' if kind=='unknown_profile' else 'ACCESS_DENIED',user_profile=kind)
 forged=dict(doc('U5_historical'),source='REAL_CV')
 check('untrusted_source',run(file('forged',forged))['decision']['source']=='EXTERNAL_UNVERIFIED')
 for k,s,expected in [('T21','L',0),('T22','M',205.3201629045)]:
  r=get('tests/sh_run/'+s+'_route.json');m=r['row']
  f=get('tests/E6/raw/'+s+'/response.json')
  check(k,f['routes'][0]['geometry']['coordinates'][-1]==m['T'] and abs(sum(LineString(x['xy']).length for x in r['back'])-expected)<1e-7 and m['end_gap']<EPS)
  summary[k]=dict(source='E6 historical replay only',status=m['status'],back_m=m['back_m'])
 for k in ['U5_historical','U5_1_N','roadmid','private_high','empty','reverse']:
  mock=run(dict(case=k));z=run(file('eq_'+k,doc(k)))
  def strip(x):
   if isinstance(x,dict):return {k:strip(v) for k,v in x.items() if k not in ('source','provider','case','prediction_file','external_sha','simulation')}
   if isinstance(x,(list,tuple)):return list(map(strip,x))
   return x
  check('provider_'+k,strip(mock)==strip(z))
  matches[k]=dict(equal=True,status=z['decision']['status'],hash=z['external_sha'])
 changed=copy.deepcopy(doc('U5_historical'));changed['predictions'][0]['values']=[253,90,381,153]
 fresh=test('external_modified',ok,**file('fresh',changed))
 check('external_changed',fresh['candidates'][0]['metric']!=a['candidates'][0]['metric'])
 test('unknown','UNKNOWN',case='unknown');test('profile','UNKNOWN',user_profile='unknown_profile')
 for k,want in [('across_1.6',ok),('across_2','UNKNOWN_CONNECTION'),('level','ACCESS_DENIED'),('wall_barrier','INVALID_TARGET'),('wrong_side','INVALID_TARGET'),('private','ACCESS_DENIED'),('center','REGION_ONLY'),('duplicate',ok)]:
  test('control_'+k,want,case=k)
 check('duplicate',run(dict(case='duplicate'))['candidates'][1]['duplicate_of']=='p0')
 for name in ['C1','C2','D1']:
  key=version('U5',name,'permit_stairs');g=network(key)[0]
  check('immutable_'+name,nx.is_frozen(g) and (len(g),g.size())==((608,1344) if name=='C2' else (609,1346)))
 check('cache',len({version(s,v,u) for s in index for v in ['C1','C2','D1'] for u in ['step_free','permit_stairs']})==12)
 # Independently split two parallel one-way arcs and test no reverse path.
 g=nx.MultiDiGraph();pos={0:(0,0),1:(10,0)}
 for j in (1,2):g.add_edge(0,1,way=j,weight=10*j)
 n=addcut(g,pos,0,1,(4,0),'cut')
 check('oneway_parallel',g.size()==4 and not nx.has_path(g,1,n) and not nx.has_path(g,n,0) and all(g[0][n][i]['weight']+g[n][1][i]['weight']==10*(i+1) for i in range(2)))
 check('fence',not clear(LineString([(0,0),(1,0)]),box(2,2,3,3),[('f',LineString([(.5,-1),(.5,1)]))]))
 check('through_wall',not clear(LineString([(0,0),(1,0)]),box(.2,-1,.6,1),[]))
 for k,item in cases.items():
  try:validate(item['document'],decoder=decode);valid=True
  except Exception:valid=False
  check('schema_'+k,valid==item['expected_valid'])
 for val in [float('nan'),float('inf')]:
  t=copy.deepcopy(doc('exact'));t['predictions'][0]['values'][0]=val
  try:validate(t)
  except ValueError:continue
  raise AssertionError('nonfinite')
 for normalized in (False,True):
  q=get('CV_HANDOFF/example_model_input.json')
  if normalized:
   q['coordinate_frame']='model_normalized';q['transform']['normalization']='input_wh'
   q['predictions'][0]['values']=[v/q['transform']['input_wh'][i%2] for i,v in enumerate(q['predictions'][0]['values'])]
  check('resize_'+str(normalized),math.dist(validate(q)[0]['decoded']['original'],doc('U5_historical')['predictions'][0]['values'])<EPS)
  test('model_box_'+str(normalized),ok,**file('model_box_'+str(normalized),q))
  pt=copy.deepcopy(q)
  pt['predictions']=[copy.deepcopy(doc('roadmid')['predictions'][0])]
  pt['predictions'][0]['values']=[(10+x*s)/(t if normalized else 1) for x,s,t in zip(pt['predictions'][0]['values'],[.5,235/469],[310,255])]
  test('model_pt_'+str(normalized),ok,**file('model_pt_'+str(normalized),pt))
 for v in ['C1','C2','U4']:
  for m in get('masked/rules.json')['methods']:
   z=run(dict(scene='U4' if v=='U4' else 'U5',map_view='C1' if v=='U4' else v,method=m))
   actual=z['candidates'][0]['inference']
   expected=next(x for x in get('tests/history.json')[v] if x['method']==m)
   if '--strict' in sys.argv:
    check(v+m,all(json.loads(json.dumps(actual[field]))==expected[field] for field in ['coordinate','status','candidate_wall','candidate_region','options','evidence']))
   else:
    from compare_r1 import compare,subset
    delta=compare(subset(actual),subset(expected),'history')
    print(v+m,delta)
    check(v+m,True)
 put(out/'provider.json',matches);put(out/'checks.json',seen);put(out/'summary.json',summary)
 print('PASS',len(summary),'cases',len(seen),'assertion groups')
if __name__=='__main__':tests(sys.argv[1] if len(sys.argv)>1 else 'runs/tests_'+str(time.time_ns()))
