from main import *
import psutil,csv,statistics
def batch(root):
 root=Path(root);root.mkdir(parents=True,exist_ok=False)
 docs=get('mock_dataset.json');t=time.perf_counter();records=[]
 for k,item in docs.items():
  s='U4' if k.startswith('U4_') else 'U5'
  req=dict(case=k,scene=s,entrance_source='predicted')
  result=run(req)
  rows=result['candidates'];status=result['decision']['status'];binding=result['attachment']
  assert (status!='INVALID_INPUT')==item['expected_valid'],k
  records.append(dict(case=k,scene=s,group=item['group'],radius=item.get('radius'),scale=item.get('scale'),status=status,valid=status!='INVALID_INPUT',mapped=bool(rows),count=len(rows),points=sum('target' in row for row in rows),boxes=sum(row['raw']['geometry_type']=='bbox_xyxy' for row in rows),bound=bool(binding),route=bool(binding),kind=binding and binding['kind'],length=result['metrics']['back_m'],reason=result['decision']['detail'],wall=any(row['intersects'] for row in rows)))
  put(root/'cases'/(k+'.json'),result)
  print(k,status,flush=True)
 put(root/'pre_eval.json',{p.name:sha(p) for p in sorted((root/'cases').glob('*'))})
 # post-hoc reference evaluation, never used to generate or select a target
 ref=Point(next(x for x in registry('U5') if x['tags']['entrance']=='main')['xy'])
 for r in records:
  r.update(ref_hit=None,error=None)
  if r['scene']=='U5' and r['group'] in ('A','B'):
   z=get(root/'cases'/(r['case']+'.json'));p=z['candidates'][0]
   r['ref_hit']=shape(p['metric']).covers(ref)
   if p.get('target'):r['error']=ref.distance(Point(p['target']))
 def stats(items):
  errs=[x['error'] for x in items if x['error']!=None]
  lengths=[x['length'] for x in items if x['length']!=None]
  return dict(n=len(items),statuses=Counter(x['status'] for x in items),valid=sum(x['valid'] for x in items),mapped=sum(x['mapped'] for x in items),point_count=sum(x['points'] for x in items),bound=sum(x['bound'] for x in items),routes=len(lengths),length_range=[min(lengths),max(lengths)] if lengths else None,coverage=len(lengths)/len(items),error_n=len(errs),error_mean=statistics.mean(errs) if errs else None,attachments=Counter(x['kind'] for x in items if x['kind']))
 save=dict(all=stats(records),groups={k:stats([r for r in records if r['group']==k]) for k in 'ABCDEF'},perturb={s+str(k):stats([r for r in records if r['radius']==k and r['scene']==s]) for s in index for k in [0,1,3,5,10]})
 put(root/'summary.json',save);put(root/'records.json',records)
 with open(root/'records.csv','w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
 put(root/'performance.json',dict(seconds=time.perf_counter()-t,peak_rss=getattr(psutil.Process().memory_info(),'peak_wset',psutil.Process().memory_info().rss)))
 print(save['all'])
if __name__=='__main__':batch(sys.argv[1] if len(sys.argv)>1 else 'runs/batch_'+str(time.time_ns()))
