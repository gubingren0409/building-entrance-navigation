from pathlib import Path
import json,sys,math
from jsonschema import Draft202012Validator
if __package__:from .decoder import decode
else:from decoder import decode
root=Path(__file__).parent
index=json.loads((root/'IMAGE_INDEX.json').read_bytes())
massgis=json.loads((root/'massgis.json').read_bytes())
def binding(scene,image_id):
 for catalog in (index,massgis):
  if scene in catalog and catalog[scene]['image_id']==image_id:
   return catalog[scene]
 raise ValueError('IMAGE_ID')
validator=Draft202012Validator(json.loads((root/'prediction.schema.json').read_bytes()))
def require(ok,msg):
 if not ok:raise ValueError(msg)
def validate(doc,scene=None,decoder=decode):
 json.dumps(doc,allow_nan=False)
 err=next(validator.iter_errors(doc),None)
 if err:raise ValueError('SCHEMA '+err.message[:160])
 s=next((k for catalog in (index,massgis) for k,v in catalog.items() if v['image_id']==doc['image_id']),None)
 require(s and (not scene or scene==s),'IMAGE_ID')
 a=binding(s,doc['image_id'])
 if a is massgis[s]:
  require(doc.get('image_sha256')==a['png_sha256'] and doc.get('building_id')==a['building'],'MASSGIS_BINDING')
  require(doc['coordinate_frame']=='original' and doc['pixel_convention']=='edge_xy'
          and all(p['class_name']=='entrance_region' and p['geometry_type']=='bbox_xyxy' for p in doc['predictions']),'MASSGIS_BOXES_ONLY')
 require([doc['image_width'],doc['image_height']]==a['size_wh'],'SIZE')
 require(doc.get('building_id',a['building'])==a['building'],'BUILDING')
 require(doc.get('image_sha256',a['png_sha256'])==a['png_sha256'],'HASH')
 require(doc.get('status')!='UNKNOWN' or not doc['predictions'],'UNKNOWN_WITH_VALUES')
 tr=doc.get('transform',{}).copy();frame=doc['coordinate_frame']
 if tr:
  require(tr.pop('normalization',None)==('input_wh' if frame=='model_normalized' else 'none'),'NORMALIZATION')
  if 'resize_wh' in tr:
   wh=tr.pop('resize_wh')
   require(all(i>0 and i==int(i) for i in wh) and min(tr['crop_xywh'][2:])>0,'RESIZE')
   ratio=[x/y for x,y in zip(wh,tr['crop_xywh'][2:])]
   require(tr.get('scale_xy',ratio)==ratio,'SCALE_MISMATCH');tr['scale_xy']=ratio
  require('scale_xy' in tr,'NO_SCALE')
  decoder(dict(size_wh=a['size_wh'],kind='point',values=tr['pad_left_top'] if frame=='model' else [x/y for x,y in zip(tr['pad_left_top'],tr['input_wh'])],frame=frame,pixel_convention='edge_xy',transform=tr))
 ids=set();rows=[]
 for p in doc['predictions']:
  require(p['prediction_id'] not in ids,'DUPLICATE_ID');ids.add(p['prediction_id'])
  require(p['class_name'] in (['entrance_region','building','unknown'] if p['geometry_type']=='bbox_xyxy' else ['door_point','entrance_region_center','approach_point','unknown']),'SEMANTICS')
  r=dict(size_wh=a['size_wh'],frame=frame,pixel_convention=doc['pixel_convention'],kind=p['geometry_type'],values=p['values'],transform=tr)
  rows.append(dict(raw=p,decoded=decoder(r)))
 return rows
if __name__=='__main__':
 try:print('OK',validate(json.loads(Path(sys.argv[1]).read_bytes())))
 except Exception as e:print('INVALID_INPUT',str(e));sys.exit(1)
