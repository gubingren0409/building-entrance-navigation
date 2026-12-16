"""Run all stages in fresh Python processes, not using saved route answers."""
import sys,subprocess,time,os,json
from pathlib import Path
from common import put,sha
def suite(out):
 out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
 env=dict(os.environ,PYTHONHASHSEED='0',PROJ_NETWORK='OFF')
 costs={}
 for name,args in [('generate',[]),('run_all_tests',[out/'tests']),('run_batch_experiments',[out/'batch']),('figures',[out])]:
  start=time.perf_counter()
  print('START',name,flush=True)
  with (out/(name+'.log')).open('wb') as log:
   result=subprocess.run([sys.executable,'-X','utf8','-B',name+'.py',*args],env=env,stdout=log,stderr=subprocess.STDOUT)
  if result.returncode:raise RuntimeError((out/(name+'.log')).read_text(encoding='utf8')[-1200:])
  costs[name]=time.perf_counter()-start
  print('PASS',name,costs[name],flush=True)
 put(out/'times.json',costs)
if __name__=='__main__':suite(sys.argv[1])
