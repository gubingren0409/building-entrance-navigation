"""Fixed test-time views. No entrance points, labels or map layers are inputs."""
import sys,json,hashlib,os
from pathlib import Path
from PIL import Image
from ultralytics import YOLO
import numpy as np

def views(model,img,scales,conf):
    results=[]
    for size in scales:
        for flip in range(2):
            pieces=[Image.fromarray(np.ascontiguousarray(np.rot90(img[:,::-1] if flip else img,k))) for k in range(4)]
            out=model.predict(source=pieces,imgsz=size,conf=conf,iou=.5,max_det=64,verbose=False,device="cpu")
            for k,z in enumerate(out):
                assert z.orig_shape==img.shape[:2]
                for row in z.boxes.data.cpu().tolist():
                    l,t,r,b,score,c=row
                    assert c==0
                    n=img.shape[0]
                    for _ in range(k):
                        l,t,r,b=n-b,l,n-t,r
                    if flip:l,r=n-r,n-l
                    results.append(dict(size=size,flip=flip,k=k,raw=row,box=[l,t,r,b],score=score))
    return results

if __name__=="__main__":
    weights,root,out=sys.argv[1:4]
    scales=[int(v) for v in sys.argv[4].split(',')]
    conf=float(sys.argv[5])
    root=Path(root)
    out=Path(out)
    out.mkdir(exist_ok=True,parents=True)
    digest=hashlib.sha256(Path(weights).read_bytes()).hexdigest()
    assert digest=="e8792464f7a4d59c7a2bb468e4b09c36824c2d4dac96e9221415fc28989d5560"
    model=YOLO(weights)
    assert model.names=={0:"entrance_region"}
    for key,info in json.loads((root/'index.json').read_bytes()).items():
        if len(sys.argv)>6 and key not in sys.argv[6:]:continue
        path=root/(info['image_id']+'.png')
        assert hashlib.sha256(path.read_bytes()).hexdigest()==info['png_sha256']
        im=np.asarray(Image.open(path).convert('RGB'))
        assert im.shape==(960,960,3)
        results=views(model,im,scales,conf)
        record=dict(image=info,weights_sha256=digest,scales=scales,conf=conf,rows=results)
        (out/(key+'.json')).write_text(json.dumps(record,indent=1))
        print(key,len(results),flush=True)
