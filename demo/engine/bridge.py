from routing import *
from CV_HANDOFF.validate_prediction import validate,index,binding
from map7 import xyfn,decode,rect
from infer import infer,facades
class MockPredictionProvider:
 def load(self,request):
  name=request['case']
  if name=='historical_box':name=request['scene']+'_historical'
  item=get('mock_dataset.json')[name]
  return item['document'],item['source']
class FilePredictionProvider:
 def load(self,request,payload=None):
  if payload is None:payload=Path(request['prediction_file']).read_bytes()
  return json.loads(payload),'EXTERNAL_UNVERIFIED'
def spatial(doc,s,view,method,source):
 rows=validate(doc,s,decode)
 grid=get('data/grids.json')[s];info=binding(s,doc['image_id'])
 ratio=1 if info is index[s] else 2
 x,dx,b,y,c,dy=grid['gt']
 if (info['gdal_geo_transform']!=[x,dx/ratio,b,y,c,dy/ratio] or
     grid['crs']!=info['crs'] or info['crs']!='EPSG:26919' or
     grid['building']!=info['building'] or [v*ratio for v in grid['size']]!=info['size_wh']):raise ValueError('GRID')
 f,_=xyfn(info['gdal_geo_transform']);local=viewdata(s,view);objs=local['objects']
 poly=shape(objs[local['building_id']]['geometry'])
 for row in rows:
  p=row['raw'];v=row['decoded']['original'];semantic=p['class_name']
  g=Point(f(*v)) if len(v)==2 else Polygon([f(*x) for x in rect(v)])
  wall=g.intersection(poly.exterior)
  row.update(metric=mapping(g),wgs84=geo(g),wall=geo(wall),wall_length=wall.length,intersects=not wall.is_empty)
  if len(v)==2:
   q=nearest_points(g,poly.exterior)[1];d=g.distance(q)
   ids=sorted(set(j for j,e,_ in facades(poly,15) if abs(e.distance(g)-d)<EPS))
   others=[(k,shape(z['geometry']).distance(g)) for k,z in objs.items() if k!=local['building_id'] and z['kind']=='building']
   row.update(nearest_wall=q.coords[0],wall_gap=d,facades=ids,inside=poly.contains(g) and d>EPS,other_buildings=others,correction=None,semantic=semantic)
   if semantic in ('door_point','approach_point'):
    row.update(status='CANDIDATE_POINT',target=g.coords[0])
   else:row.update(status='REGION_ONLY')
  elif semantic!='entrance_region':row.update(status='NO_PREDICTION')
  else:
   request=dict(sample_id=s,building_id=info['building'],prediction_id=p['prediction_id'],source=source,geometry_type='Polygon',geometry=mapping(g),purpose='APPROACH_OUTSIDE',crs=grid['crs'])
   result=infer(local,request,get('masked/rules.json'),[method])[0]
   row.update(inference=result,status=result['status'],semantic='approach_point' if method=='B4' else 'door_point')
   if result['coordinate']:row.update(target=result['options'][0]['xy'])
 return rows
