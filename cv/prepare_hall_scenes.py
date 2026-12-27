"""Extract native MassGIS RGB windows. Run with rasterio and Pillow, passing the tile ZIP directory."""
from pathlib import Path
from hashlib import sha256
import sys
import json
import rasterio
from rasterio.windows import Window
import numpy as np
from PIL import Image

URL = "https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/images/coq2023_15cm_jp2/"
TILES = (("19TCG255935", "0039794fc75dec6e84a13bf3e9d9bf065f5e41b8bf27177da0c4321a635d0b7e"),
         ("19TCG255920", "05690563b13b38644c0241a89f91d818e6e85f511eba723b34ecb96150f2ea33"))
CENTERS = {"sever": (29530656,325827.4584,4693510.3888),
           "university": (29530618,325696.2904,4693523.7177),
           "harvard": (29934296,325604.3333,4693569.6703),
           "matthews": (29824107,325605.524679,4693482.804284),
           "straus": (29789621,325572,4693492.152973),
           "lehman": (29633562,325578.09738985,4693432.593657),
           "widener": (29725638,325742.339606,4693412.406747),
           "houghton": (29633581,325787.179890,4693381.194663)}


def prepare(folder, output):
    output.mkdir(exist_ok=True, parents=True)
    index = {}
    for name, digest in TILES:
        if sha256((folder/(name+".zip")).read_bytes()).hexdigest() != digest:
            raise ValueError(name)
    for key, (way,x,y) in CENTERS.items():
        col, row = round((x-325500)/.15)-480, round((4695000-y)/.15)-480
        parts, sources = [], []
        for i,(name,digest) in enumerate(TILES):
            start, end = max(0,row-i*10000), min(10000,row+960-i*10000)
            if start >= end:
                continue
            window = [col,start,960,end-start]
            with rasterio.open("zip://"+folder.as_posix()+"/"+name+".zip!"+name+".jp2") as ds:
                assert ds.crs.to_epsg()==6348 and ds.shape==(10000,10000)
                assert ds.transform.almost_equals(rasterio.Affine(.15,0,325500,0,-.15,4695000-i*1500))
                parts.append(ds.read([1,2,3], window=Window(*window)))
                sources.append(dict(url=URL+name+".zip", sha256=digest, window=window))
        rgb = np.concatenate(parts,axis=1).transpose(1,2,0)
        assert rgb.shape == (960,960,3)
        image_id = "GUIDE_"+key.upper()+"_MA23"
        path = output/(image_id+".png")
        Image.fromarray(rgb).save(path)
        index[key] = dict(building="way/"+str(way), crs="EPSG:6348", image_id=image_id,
                          size_wh=[960,960], png_sha256=sha256(path.read_bytes()).hexdigest(),
                          gdal_geo_transform=[325500+col*.15,.15,0,4695000-row*.15,0,-.15],
                          credit="MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS",
                          sources=sources)
    (output/"index.json").write_text(json.dumps(index,indent=2),encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(),Path(__file__).resolve().parents[1]/"demo/guide_scenes")
