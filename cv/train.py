"""Train a single-class detector on a Roboflow YOLO detection export."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import re
import zipfile

import yaml
from PIL import Image


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unpack(archive, dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as z:
        if sum(x.file_size for x in z.infolist()) > 2_000_000_000:
            raise ValueError("Dataset exceeds 2 GB")
        for member in z.infolist():
            if not (dest / member.filename).resolve().is_relative_to(dest.resolve()):
                raise ValueError("Invalid ZIP path")
        z.extractall(dest)
    return dest


def dataset(root):
    configs = list(root.rglob("data.yaml"))
    if len(configs) != 1:
        raise ValueError("Expected one Roboflow data.yaml")
    cfg = yaml.safe_load(configs[0].read_text(encoding="utf8"))
    names = cfg["names"]
    if names not in (["entrance_region"], {0: "entrance_region"}, {"0": "entrance_region"}):
        raise ValueError("Use exactly one object detection class: entrance_region")
    # Never run download instructions or follow arbitrary paths in an imported YAML.
    base = configs[0].parent
    spec = {"path": str(base.resolve()), "names": ["entrance_region"]}
    seen, report = {}, {}
    for split, folder in (("train", "train"), ("val", "valid"), ("test", "test")):
        if split == "val" and not (base / folder).exists():
            folder = "val"
        images = base / folder / "images"
        if split == "test" and not images.exists():
            continue
        counts = Counter()
        for img in sorted(images.iterdir()):
            if img.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                continue
            with Image.open(img) as im:
                digest = hashlib.sha256(im.convert("RGB").tobytes()).hexdigest()
            original = img.stem.split(".rf.")[0]
            group = re.match(r"^(19TCG\d{6})[_-]", original, re.I)
            if re.match(r"^U[45][_-]", original, re.I):
                raise ValueError("Keep navigation scenes out of training and validation")
            for key in [digest, original] + ([group[1].upper()] if group else []):
                if seen.setdefault(key, split) != split:
                    raise ValueError(f"Split leakage: {key}. Group by source tile/building.")
            label = base / folder / "labels" / (img.stem + ".txt")
            if not label.is_file():
                raise ValueError(f"Missing {label.name}. Use an empty txt for checked negatives.")
            rows = label.read_text().strip().splitlines()
            counts["images"] += 1
            counts["background"] += int(not rows)
            for line in rows:
                cls, x, y, w, h = map(float, line.split())
                if not (cls == 0 and 0 < w <= 1 and 0 < h <= 1
                        and w/2 - 1e-5 <= x <= 1 - w/2 + 1e-5
                        and h/2 - 1e-5 <= y <= 1 - h/2 + 1e-5):
                    raise ValueError(f"Invalid YOLO detection: {label.name}")
                counts["boxes"] += 1
        if not counts["boxes"] and split != "test":
            raise ValueError(f"{folder} needs positive examples")
        if counts["images"]:
            spec[split] = f"{folder}/images"
            report[split] = dict(counts)
    path = base / "checked.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf8")
    print(report)
    return path, report


def train(archive, run_dir, epochs=50, *, small_data=False):
    import torch
    import ultralytics
    from ultralytics import YOLO
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)
    config, counts = dataset(unpack(archive, run_dir / "dataset"))
    params = dict(epochs=epochs, imgsz=640, batch=8, patience=12, seed=42,
                  device=0 if torch.cuda.is_available() else "cpu", workers=2,
                  fliplr=0.5, flipud=0.5, degrees=15, mosaic=0.3, close_mosaic=8,
                  project=str(run_dir), name="entrance")
    if small_data:
        # With 20 images, batch=4 and nbs=4 give five optimizer updates per epoch.
        params.update(imgsz=960, batch=4, nbs=4, patience=40, optimizer="AdamW",
                      lr0=0.0005, lrf=0.05, cos_lr=True, warmup_epochs=2,
                      freeze=10, mosaic=0.0, close_mosaic=0, scale=0.2, translate=0.05,
                      hsv_s=0.25, hsv_v=0.20, degrees=20)
    model = YOLO("yolo11n.pt")
    model.train(data=str(config), **params)
    best = Path(model.trainer.best)
    stats = dict(dataset_sha256=sha(archive), counts=counts, params=params,
                 ultralytics=ultralytics.__version__, torch=str(torch.__version__),
                 base="yolo11n.pt", best_sha256=sha(best))
    (run_dir / "training.json").write_text(json.dumps(stats, indent=2))
    return best
