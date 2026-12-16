from main import *
out=Path('runs')/('demo_'+str(time.time_ns()))
for label,opts in [('registered',dict(map_view='D1')),('file',dict(provider='file',prediction_file='examples/external_prediction.json')),('direct',dict(mode='direct_to_entrance')),('missing_steps',dict(map_view='C2')),('visitor',dict(user_profile='ordinary_visitor'))]:
 if label=='file':opts.pop('provider')  # exercise automatic file selection
 z=run(opts,out/label)
 if label=='file':
  assert z['decision']['source']=='EXTERNAL_UNVERIFIED' and z['external_sha']==sha(opts['prediction_file'])
 print(label,z['decision']['status'],z['metrics']['total_m'])
print(out.resolve())
