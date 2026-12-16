from common import *
from CV_HANDOFF.validate_prediction import validate,index
from map7 import xyfn
import csv,copy
def pred(values,cls='entrance_region',conf=None,**kw):
 return dict(prediction_id='p',geometry_type='point' if len(values)==2 else 'bbox_xyxy',values=values,confidence=conf,class_name=cls,**kw)
def doc(s,*items):
 a=index[s];w,h=a['size_wh']
 return dict(schema_version='1.0',image_id=a['image_id'],image_sha256=a['png_sha256'],building_id=a['building'],image_width=w,image_height=h,coordinate_frame='original',pixel_convention='edge_xy',predictions=[dict(x,prediction_id=f'p{i}') for i,x in enumerate(items)])
rows={}
def add(k,g,d,valid=True,**meta):
 source={'A':'D0_R1_AI_REPLAY','B':'SYNTHETIC_PERTURBATION','E':'MOCK_GENERATED'}.get(g,'SYNTHETIC_CONTROL')
 rows[k]=dict(group=g,source=source,expected_valid=valid,document=d,**meta)
for s in ['U4','U5']:
 a=index[s];r=next(x for x in get('task/inputs/examples.json') if x['case']==s+'_historical')
 assert r['image_sha256']==a['png_sha256']
 v=r['values'];b=pred(v);original=doc(s,b)
 add(s+'_historical','A',original)
 f,inv=xyfn(a['gdal_geo_transform'])
 for radius in [0,1,3,5,10]:
  for direction,(dx,dy) in (dict(O=(0,0)) if not radius else dict(N=(0,1),S=(0,-1),E=(1,0),W=(-1,0),NE=(1,1),NW=(-1,1),SE=(1,-1),SW=(-1,-1))).items():
   shift=[radius*t/(math.hypot(dx,dy) or 1) for t in [dx,dy]]
   vals=[z+shift[i%2]/a['gdal_geo_transform'][1 if i%2==0 else 5] for i,z in enumerate(v)]
   add(f'{s}_{radius}_{direction}','B',doc(s,pred(vals)),radius=radius,shift=shift,original=v)
 for scale in [.6,.8,1,1.2,1.5]:
  vals=[z+(scale-1)*(z-v[(i+2)%4])/2 for i,z in enumerate(v)]
  add(f'{s}_scale_{scale}','B',doc(s,pred(vals)),scale=scale,original=v)
sc=get('masked/C1.json');poly=shape(sc['objects'][sc['building_id']]['geometry'])
N={e['id']:xy(e['lon'],e['lat']) for e in get('data/U_osm.json')['elements'] if e['type']=='node'}
top,foot,other,private=[Point(N[i]) for i in [8723387673,8723387674,391540194,389964664]]
mid=LineString([top,foot]).interpolate(.5,normalized=True)
def pt(p,cls='approach_point',**kw):return pred(list(inv(p.x,p.y)),cls,**kw)
def u(*items):return doc('U5',*items)
neighbor=shape(sc['objects']['way/29633581']['geometry'])
a,z=nearest_points(poly,neighbor)
for k,p,cls in [('wall',poly.exterior.interpolate(poly.exterior.project(top)+3),'door_point'),('outside',Point(top.x,top.y+2),'door_point'),('inside',poly.representative_point(),'door_point'),('center',Point(f(319.5,120)),'entrance_region_center'),('stair',mid,'approach_point'),('neighbor',neighbor.representative_point(),'door_point'),('rear',private,'door_point'),('equidistant',LineString([a,z]).interpolate(.5,normalized=True),'unknown'),('unsupported',Point(f(550,15)),'unknown')]:
 add(k,'C',u(pt(p,cls)))
rear=pred([210,355,300,410])
for k,items in dict(overlap=[b,pred([250,87,391,158])],far=[b,pt(other)],front_back=[b,rear],private_high=[pt(private,'door_point',conf=.99),dict(b,confidence=.1)],ordinary=[b,dict(rear,class_name='building')],equal=[dict(b,confidence=.5),dict(rear,confidence=.5)],no_access=[pt(private,'door_point'),pt(poly.centroid,'door_point')],two_roads=[pt(mid),pt(foot)],duplicate=[b,b]).items():add(k,'D',u(*items))
add('empty','E',u());add('unknown','E',dict(u(),status='UNKNOWN'))
model=dict(original,coordinate_frame='model',transform=dict(crop_xywh=[0,0,580,469],pad_left_top=[10,10],input_wh=[310,255],resize_wh=[290,235],normalization='none'))
for k,d in dict(bad_id=dict(original,image_id='missing'),wrong_building=dict(original,building_id='way/1'),wrong_size=dict(original,image_width=10),bad_hash=dict(original,image_sha256='x'),missing_transform=dict(original,coordinate_frame='model'),nonnumeric=u(pred([None,2],'door_point')),notfinite=u(pred(['NaN',2],'door_point')),reverse=u(pred([3,2,1,4])),zero=u(pred([2,1,2,5])),outside_frame=u(pred([-1,2,5,8])),padding=dict(model,predictions=[pred([0,0,4,6])]),missing={},duplicate_id=dict(original,predictions=[b,b]),double=dict(model,coordinate_frame='original'),wrong_level_type=u(dict(b,level='1'))).items():add(k,'E',d,False)
dx,dy=[(x-y)/top.distance(foot) for x,y in zip(foot.coords[0],top.coords[0])]
for m in [0,.1,.3,.5,1,1.5,1.6,2,5]:
 for k,p,i,j in [('along',top,dx,dy),('across',mid,dy,-dx),('inward',top,-dx,-dy),('outward',foot,dx,dy)]:
  if not m and k=='inward':continue
  add(f'{k}_{m}','F',u(pt(Point(p.x+m*i,p.y+m*j))),offset=m,axis=k)
for k,p in dict(exact=pt(top,'door_point'),east03=pt(Point(top.x+.3,top.y),'door_point'),base=pt(foot),roadmid=pt(LineString([foot,other]).interpolate(.5,normalized=True)),level=pt(mid,level=1),wrong_side=pt(Point(f(80,210))),private=pt(private,'door_point'),gap=pt(Point(top.x+6,top.y+3)),wall_barrier=pt(shape(sc['objects']['way/940438792']['geometry']).interpolate(.5,normalized=True)),offwall=pt(Point(top.x,top.y+1),'door_point')).items():add(k,'F',u(p))
for key,p in [('bbox',original),('point',rows['roadmid']['document']),('multiple',rows['private_high']['document']),('empty',u()),('model_input',dict(model,predictions=[pred([10+v[0]/2,10+v[1]*235/469,10+v[2]/2,10+v[3]*235/469])]))]:
 put('CV_HANDOFF/example_'+key+'.json',p)
put('examples/external_prediction.json',original)
put('mock_dataset.json',rows)
with open('mock_dataset.csv','w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['case','group','source','expected_valid','document'])
 for k,r in rows.items():
  w.writerow([k,r['group'],r['source'],r['expected_valid'],json.dumps(r['document'])])
  try:validate(r['document']);ok=True
  except Exception:ok=False
  assert ok==r['expected_valid'],k
print(len(rows),Counter(r['group'] for r in rows.values()))
