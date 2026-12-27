"""Appearance-only approach proposals along building outlines. Inputs exclude paths and entrance points."""
import numpy as np
from PIL import Image, ImageFilter
from shapely.geometry import Point
from shapely.geometry.polygon import orient
import math

def proposals(path,info,footprint):
    img=np.asarray(Image.open(path).convert("RGB").filter(ImageFilter.GaussianBlur(1.6)),dtype=np.float32)
    img=110*np.log(img+14)
    x,a,_,y,_,b=info["gdal_geo_transform"]
    boundary=orient(footprint,sign=1).exterior
    centers=[]
    for d in np.arange(0,boundary.length,.3):
        pt=boundary.interpolate(d)
        left=boundary.interpolate((d-1.1)%boundary.length)
        right=boundary.interpolate((d+1.1)%boundary.length)
        delta=np.array([right.x-left.x,right.y-left.y])
        if np.linalg.norm(delta)<2.05:continue
        v=delta/np.linalg.norm(delta)
        u=np.array([v[1],-v[0]])
        if any(footprint.contains(Point(pt.x+t*u[0],pt.y+t*u[1])) for t in (1.,3.,5.)):continue
        centers.append(([pt.x,pt.y],u,v))
    p,u,v=np.array(centers).transpose(1,0,2)
    def colors(side,along):
        coords=p[:,None,None,:]+v[:,None,None,:]*side[None,None,:,None]+u[:,None,None,:]*along[None,:,None,None]
        return img[np.clip(((coords[...,1]-y)/b).astype(int),0,959),np.clip(((coords[...,0]-x)/a).astype(int),0,959)]
    all_rows=[]
    for width in (1.5,2.1,3.,4.2,6.,8.4):
        along=np.arange(.6,6.1,.3)
        step=min(.8,width*.2)
        h=width*.5
        # Parallel edges delimiting a strip, with similar appearance on both inside edges.
        a1,a2,a3,a4,a5=np.moveaxis(colors(np.array([-h-step,-h+step,0,h-step,h+step]),along),2,0)
        L=a2-a1;R=a4-a5
        norm=lambda t:np.sqrt(np.mean(t*t,axis=-1))
        response=np.minimum(norm(L),norm(R))-.38*norm(a2-a4)-.18*norm(.5*(a2+a4)-a3)
        response=np.minimum(response,70)
        weight=np.maximum(response[:,:12].mean(1),response[:,6:].mean(1))
        for j in np.where(weight>=10)[0]:
            all_rows.append((float(weight[j]),float(width),int(j)))
    results=[]
    for score,width,j in sorted(all_rows,reverse=True):
        if any(math.dist(p[j],item['center'])<max(2.5,(width+item["width"])/3) for item in results):continue
        quad=[(p[j]+u[j]*i+v[j]*l).tolist() for i,l in ((-1.2,-width/2),(-1.2,width/2),(2.8,width/2),(2.8,-width/2))]
        results.append(dict(center=p[j].tolist(),width=width,score=round(score,3),polygon=quad))
        if len(results)>=24:break
    return results
