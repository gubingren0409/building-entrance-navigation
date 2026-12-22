"""Prepare georeferenced public MassGIS chips; no labels or OSM door lookups."""
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
from PIL import Image
import rasterio
from rasterio.warp import reproject, Resampling

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "demo/local"
OUT = LOCAL / "massgis"
HANDOFF = ROOT / "demo/engine/CV_HANDOFF"
CREDIT = "MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS"
URL = "https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/images/coq2023_15cm_jp2/"
DEMO = "19TCG255920"
SPLITS = {"19TCG255935": ("train", 40), "19TCG240920": ("valid", 10)}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source(tile):
    archive = LOCAL / (tile + ".verified.zip")
    if not archive.exists():
        archive = LOCAL / (tile + ".zip")
    expected = json.loads((Path(__file__).parent / "tiles.json").read_bytes())[tile]
    if digest(archive) != expected:
        raise ValueError(f"Check {URL}{tile}.zip")
    path = LOCAL / (tile + ".jp2")
    with zipfile.ZipFile(archive) as z:
        path.write_bytes(z.read(path.name))
    return rasterio.open(path)


def scenes():
    original = json.loads((HANDOFF / "IMAGE_INDEX.json").read_bytes())
    index = {}
    OUT.mkdir(parents=True, exist_ok=True)
    with source(DEMO) as src:
        for scene, old in original.items():
            x, dx, _, y, _, dy = old["gdal_geo_transform"]
            gt = [x, dx/2, 0, y, 0, dy/2]
            width, height = [2*n for n in old["size_wh"]]
            dest = np.zeros((3, height, width), dtype=np.uint8)
            reproject(rasterio.band(src, [1, 2, 3]), dest,
                      dst_transform=rasterio.Affine.from_gdal(*gt), dst_crs=old["crs"],
                      resampling=Resampling.bilinear, dst_nodata=0)
            if np.all(dest == 0, axis=0).mean() > 0.01:
                raise ValueError(f"Incomplete scene {scene}")
            name = scene + "_MA23"
            path = OUT / (name + ".png")
            Image.fromarray(dest.transpose(1, 2, 0)).save(path)
            index[scene] = dict(image_id=name, building=old["building"], size_wh=[width, height],
                                png_sha256=digest(path), png_member="massgis/" + path.name,
                                crs=old["crs"], gdal_geo_transform=gt, credit=CREDIT,
                                source=URL + DEMO + ".zip", version="MassGIS 2023")
    (OUT / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf8")
    frozen = HANDOFF / "massgis.json"
    if frozen.exists() and index != json.loads(frozen.read_bytes()):
        raise ValueError("Different PNG or grid. Check the environment and source before registering.")
    with zipfile.ZipFile(OUT / "navigation.zip", "w") as z:
        for item in index.values():
            path = LOCAL / item["png_member"]
            z.write(path, path.name)
        z.write(OUT / "index.json", "index.json")
    print("Prepared", OUT / "navigation.zip", flush=True)


def chips():
    records = []
    for tile, (split, count) in SPLITS.items():
        with source(tile) as src:
            # 144 m squares on a 150 m grid. Leave a margin at tile boundaries.
            rgb = src.read([1, 2, 3]).transpose(1, 2, 0)
            if rgb.shape != (10000, 10000, 3):
                raise ValueError("Unexpected tile resolution")
            folder = OUT / split
            folder.mkdir(exist_ok=True)
            scores = []
            for row in range(10):
                for col in range(10):
                    x, y = col*1000+20, row*1000+20
                    if split == "train" and (row < 5 or col >= 8):
                        continue  # contiguous campus blocks north of the two libraries
                    block = rgb[y:y+960:4, x:x+960:4].mean(axis=2)
                    # Skip mostly water or empty fields; keep varied built environments.
                    scores.append((float(np.abs(np.diff(block, axis=1)).mean()), x, y))
            with zipfile.ZipFile(OUT / (split + ".zip"), "w") as z:
                for _, x, y in sorted(scores, reverse=True)[:count]:
                    path = folder / f"{tile}_{x}_{y}.jpg"
                    Image.fromarray(rgb[y:y+960, x:x+960]).save(path, quality=94)
                    z.write(path, path.name)
                    records.append(dict(file=path.name, split=split, tile=tile, sha256=digest(path),
                                        window=[x, y, 960, 960], crs=str(src.crs), credit=CREDIT))
            print(split, count, flush=True)
    (OUT / "chips.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    import sys
    with rasterio.Env(GDAL_NUM_THREADS="2", OPJ_NUM_THREADS="2"):
        scenes()
        if "--scenes-only" not in sys.argv:
            chips()
