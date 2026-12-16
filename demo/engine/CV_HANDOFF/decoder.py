import math
def require(ok,msg):
 if not ok:raise ValueError(msg)
def vector(a,n):
 require(isinstance(a,list) and len(a)==n and all(type(v) in (float,int) and math.isfinite(v) for v in a),'INVALID_NUMBERS')
 return a
def decode(r):
 from fractions import Fraction
 W,H=r['size_wh'];point=r['kind']=='point'
 require(point or r['kind']=='bbox_xyxy','BAD_KIND')
 v=vector(r['values'],2 if point else 4)
 if not point:require(v[0]<v[2] and v[1]<v[3],'REVERSED_BOX')
 frame=r['frame'];conv=r['pixel_convention']
 require(frame in ['original','model','model_normalized'],'FRAME')
 require(conv=='edge_xy' or (conv=='index_center' and point and frame!='model_normalized' and all(int(t)==t for t in v)),'CONVENTION')
 if frame=='original':
  require(not r.get('transform'),'DOUBLE_TRANSFORM')
  tr=dict(scale_xy=[1,1],input_wh=[W,H],pad_left_top=[0,0])
 else:
  tr=r.get('transform');require(isinstance(tr,dict),'MISSING_TRANSFORM')
 require(not set(tr)-{'scale_xy','input_wh','pad_left_top','crop_xywh'},'UNSUPPORTED_TRANSFORM')
 size=vector(tr.get('input_wh'),2);scale=vector(tr.get('scale_xy'),2);pad=vector(tr.get('pad_left_top'),2)
 crop=vector(tr.get('crop_xywh',[0,0,W,H]),4)
 require(min(crop[:2]+pad)>=0 and min(crop[2:]+size+scale)>0 and all(int(t)==t for t in size),'BAD_TRANSFORM')
 require(all(crop[i]+crop[i+2]<=[W,H][i] and pad[i]+scale[i]*crop[i+2]<=size[i]+1e-9 for i in range(2)),'INVALID_CROP')
 edge=[z*size[i%2] if frame=='model_normalized' else z+(.5 if conv=='index_center' else 0) for i,z in enumerate(v)]
 require(all(0<=z<=size[i%2] for i,z in enumerate(edge)),'OUTSIDE_FRAME')
 if frame=='model_normalized':require(all(0<=z<=1 for z in v),'OUTSIDE_FRAME')
 orig=[(z-pad[i%2])/scale[i%2]+crop[i%2] for i,z in enumerate(edge)]
 # Compute the declared decimal content edges exactly, rounding just once
 # into the caller's coordinate system. No tolerance band in padding.
 if frame!='original':
  def exact(x):return Fraction(str(x))
  for i in range(2):
   divisor=exact(size[i]) if frame=='model_normalized' else 1
   left=exact(pad[i])
   span=exact(scale[i])*exact(crop[i+2])
   # Recognize an integer output size encoded by its binary64 resize ratio.
   # Compare metadata only. Never round or relax the observed coordinate.
   count=round(span)
   if (0<count<=2**31-1 and 0<crop[i+2]<=2**31-1
       and int(crop[i+2])==crop[i+2] and scale[i]==count/int(crop[i+2])):
    span=Fraction(count)
   right=left+span
   lo,hi=float(left/divisor),float(right/divisor)
   require(lo<hi,'UNRESOLVABLE_CONTENT')
   for k in range(i,len(v),2):
    raw=v[k] if frame=='model_normalized' else edge[k]
    require(lo<=raw<=hi,'IN_PADDING')
    if raw==lo:orig[k]=crop[i]
    elif raw==hi:orig[k]=crop[i]+crop[i+2]
 require(all(crop[i%2]<=z<=crop[i%2]+crop[2+i%2] for i,z in enumerate(orig)),'IN_PADDING')
 if not point:require(orig[0]<orig[2] and orig[1]<orig[3],'DEGENERATE_BOX')
 return dict(edge=edge,original=orig,crop=crop,scale=scale,pad=pad)
