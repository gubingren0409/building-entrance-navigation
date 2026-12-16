from common import *
import ast
def obj(props,required):
 return dict(type='object',properties=props,required=required,additionalProperties=False)
def vec(n):return dict(type='array',items={'type':'number'},minItems=n,maxItems=n)
def enum(*x):return dict(enum=x)
string=dict(type='string',minLength=1,pattern=r'\S')
size=dict(type='integer',minimum=1)
item=obj(dict(prediction_id=string,geometry_type=enum('point','bbox_xyxy'),values=dict(anyOf=[vec(2),vec(4)]),confidence=dict(type=['null','number'],minimum=0,maximum=1),class_name=enum('entrance_region','door_point','entrance_region_center','approach_point','unknown','building'),level=dict(type='integer')),['prediction_id','geometry_type','values','class_name'])
tr=obj(dict(crop_xywh=vec(4),input_wh=vec(2),scale_xy=vec(2),resize_wh=vec(2),pad_left_top=vec(2),normalization=enum('input_wh','none')),['crop_xywh','input_wh','pad_left_top'])
props=dict(schema_version=enum('1.0'),image_id=string,image_width=size,image_height=size,coordinate_frame=enum('original','model','model_normalized'),pixel_convention=enum('edge_xy','index_center'),predictions=dict(type='array',items=item,maxItems=64))
schema=obj(dict(**props,building_id=string,image_sha256=string,transform=tr,status=enum('OK','UNKNOWN'),source=string,model_version=string),list(props))
schema['$schema']='https://json-schema.org/draft/2020-12/schema'
schema['if']={'properties':{'coordinate_frame':{'const':'original'}}}
schema['then']={'not':{'required':['transform']}}
schema['else']={'required':['transform']}
put('CV_HANDOFF/prediction.schema.json',schema)
put('CV_HANDOFF/IMAGE_INDEX.json',{k:dict(**v,scope='internal geometry only',version='D0-R1') for k,v in get('task/inputs/index.json')['scenes'].items()})
s=Path('map7.py').read_text(encoding='utf8')
Path('CV_HANDOFF/decoder.py').write_text('import math\n'+s[s.index('def require'):s.index('def path(')],encoding='utf8')
