"""End-to-end checks. Use a fresh destination under the project."""
import subprocess, sys, json, hashlib
from pathlib import Path
from main import run, put, get
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=False)
box=get('CV_HANDOFF/example_bbox.json')
box['predictions'][0].update(values=[271,79,361,141],prediction_id='newBox')
point=get('CV_HANDOFF/example_point.json')
point['predictions'][0].update(values=[322,128],class_name='door_point')
put(out/'point.json',point)
(out/'box.json').write_bytes((json.dumps(box,indent=3)+'  \r\n').encode())
(out/'bad.json').write_bytes(b'{"predictions":')
(out/'zero.json').write_bytes(b'')
def file(name):return dict(prediction_file=str(out/(name+'.json')))
B=file('box')
E=dict(prediction_file='CV_HANDOFF/example_empty.json')
ok='CONTROLLED_DEMO'
bad='INVALID_INPUT'
conflict='ID_COORDINATE_CONFLICT'
tests=[
 ('auto',B,ok),('explicit',dict(B,provider='file'),ok),
 ('empty',E,'NO_PREDICTION'),('empty_file',dict(E,provider='file'),'NO_PREDICTION'),
 ('missing',file('missing'),bad),('bad',file('bad'),bad),('zero',file('zero'),bad),
 ('mock',dict(B,provider='mock'),bad),('no_path',dict(provider='file'),bad),
 ('registered',dict(B,entrance_source='registered'),conflict),
 ('door',dict(B,door_id='node/8723387673'),conflict),
 ('D1',dict(B,map_view='D1'),conflict),
 ('integer',file('point'),'INVALID_TARGET'),
 ('approach',dict(prediction_file='CV_HANDOFF/example_point.json'),ok),
 ('C2',dict(B,map_view='C2'),'UNKNOWN_CONNECTION'),
 ('visitor',dict(B,user_profile='ordinary_visitor'),'ACCESS_DENIED'),
 ('history',{},ok),('registry',dict(map_view='D1'),ok)]
rows=[]
for label,args,status in tests:
 for mode in ['api','cli']:
  dest=out/mode/label
  if mode=='api':
   run(args,dest)
  else:
   cmd=[sys.executable,'-X','utf8','-B','main.py','--out',str(dest)]
   for k,v in args.items():cmd.extend(['--'+k.replace('_','-'),v])
   print(cmd,flush=True)
   subprocess.run(cmd,check=True)
  z=get(dest/'result.json')
  d=z['decision']
  assert d['status']==status,(label,d)
  f=args.get('prediction_file')
  refused=label in ('mock','registered','door','D1','no_path')
  if refused:assert d['source']=='NONE'
  elif f:
   assert d['source']=='EXTERNAL_UNVERIFIED' and z['request']['provider']=='file'
   if Path(f).exists():
    payload=Path(f).read_bytes()
    assert z['external_sha']==hashlib.sha256(payload).hexdigest()
    if label not in ('bad','zero'):assert z['original']==json.loads(payload)
  else:assert d['source']==('OSM_REFERENCE' if label=='registry' else 'D0_R1_AI_REPLAY')
  if refused or not f or label=='missing':assert z['external_sha'] is None
  if status!=ok:assert z['attachment'] is None and z['metrics']['back_m'] is None
  if label=='integer':assert z['candidates'][0]['semantic']=='door_point'
  if label=='approach':assert z['attachment']['semantic']=='approach_point'
  if mode=='cli':assert z==get(out/'api'/label/'result.json')
  rows.append(dict(case=label,mode=mode,args=args,status=status,source=d['source'],provider=z['request']['provider'],sha=z['external_sha'],back_m=z['metrics']['back_m']))
  put(out/'summary.json',rows)
print('PASS',len(rows))

