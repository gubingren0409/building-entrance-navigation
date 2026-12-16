"""Read-only validation of project archives and local image grids."""
from pathlib import Path
import json,hashlib,zipfile,sys,csv,platform
from PIL import Image
from importlib.metadata import version
def get(p):return json.loads(Path(p).read_bytes())
def h(b):return hashlib.sha256(b).hexdigest()
def put(p,x):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(x,ensure_ascii=False,indent=1,allow_nan=False),encoding='utf8')
index=get('task/inputs/index.json')
def grid(root,s):
 a=index['scenes'][s]
 for k in ['png','tif']:
  assert h((root/a[k+'_member']).read_bytes())==a[k+'_sha256']
 with Image.open(root/a['tif_member']) as t,Image.open(root/a['png_member']) as p:
  assert list(p.size)==list(t.size)==a['size_wh'] and t.mode=='RGB' and p.convert('RGB').tobytes()==t.tobytes()
  tags=t.tag_v2;keys=tags[34735];vk={keys[i]:keys[i+3] for i in range(4,len(keys),4)}
  assert vk[1025]==1 and vk[3076]==9001 and a['crs']=='EPSG:'+str(vk[3072])
  if 34264 in tags:
   m=tags[34264];g=[m[3],m[0],m[1],m[7],m[4],m[5]]
  else:
   x,y,_,X,Y,_=tags[33922];dx,dy,_=tags[33550];g=[X-x*dx,dx,0.,Y+y*dy,0.,-dy]
  assert g==a['gdal_geo_transform']
  return dict(gt=g,crs=a['crs'],size=list(p.size),image=a['image_id'],rgb=h(t.tobytes()),metadata=tags[42112],type='PixelIsArea',building=a['building'])
def audit(base,dest):
 receipt={}
 for l in Path('task/SHA256SUMS.txt').read_text().splitlines():
  digest,n=l.split('  ',1)
  if not n.startswith('checks/'):assert h((Path('task')/n).read_bytes())==digest
 for (name,digest),sub,local in zip(index['archives'].items(),['D0_20261215','D0_R1_20261215','E6_20261216'],['package','out','']):
  root=base/sub/local;f=base/sub/name;assert h(f.read_bytes())==digest
  receipt[name]=dict(path=str(f.resolve()),sha256=digest,files={})
  with zipfile.ZipFile(f) as z:
   assert z.testzip() is None
   def check(n):
    data=z.read(n);assert data==(root/n).read_bytes(),n
    receipt[name]['files'][n]=h(data);return data
   if sub.startswith('D0_2'):
    data=check(index['osm']['member']);assert h(data)==index['osm']['sha256']
    dest.mkdir(exist_ok=True);(dest/'U_osm.json').write_bytes(data)
   elif sub.startswith('D0_R'):
    meta=json.loads(check('MAPPING_CHECKS.json'))
    first=json.loads(check('logs/A_first.json'))
    usage=next(x for x in csv.DictReader(check('SOURCE_USAGE_MATRIX.csv').decode('utf-8-sig').splitlines()) if x['id']=='A-U')
    grids={}
    for s,a in index['scenes'].items():
     for k in ('png_member','tif_member'):check(a[k])
     grids[s]=grid(root,s)
     assert next(x for x in get('task/inputs/examples.json') if x['image_id']==a['image_id'] and x['source']=='D0_R1_AI_REPLAY')['values']==first[s]['box']
    put(dest/'grids.json',grids)
    receipt[name].update(usage=usage,pixel=meta['pixel'],operation=meta['operation'])
   else:
    for n in ['external','scene_data','planner','frozen_scene/native_adapter']:check('kernel/src/'+n+'.py')
    log=root/'pack.log'
    if log.exists():receipt[name]['cold']=dict(path=str(log.resolve()),sha=h(log.read_bytes()),markers=[x for x in log.read_text(encoding='utf8').splitlines() if 'REPLAY_PASS' in x or 'PASS FINAL' in x])
 receipt['env']=dict(python=platform.python_version(),**{x:version(x) for x in ['pyproj','shapely','Pillow','numpy','matplotlib']})
 put(dest/'sources.json',receipt);print(receipt['env'],grids)
if __name__=='__main__':audit(Path(sys.argv[1]),Path(sys.argv[2]))

