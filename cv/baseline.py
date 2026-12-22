"""Tiny cosine nearest-neighbor region detector, separate from the YOLO experiment."""
from pathlib import Path
import hashlib
import json
import time

import numpy as np
from PIL import Image

from cv.predict import read_scene, document

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "demo/local/massgis"
INDEX = ROOT / "demo/engine/CV_HANDOFF/massgis.json"
SEEDS = Path(__file__).with_name("seed.json")
SIDE = 12


def features(patches):
    values = patches.reshape(-1, SIDE * SIDE).astype("float32")
    values -= values.mean(axis=1, keepdims=True)
    return values / np.maximum(np.linalg.norm(values, axis=1, keepdims=True), 1e-5)


def fit():
    samples = {"positive": [], "negative": []}
    inputs = {}
    for name, groups in json.loads(SEEDS.read_bytes()).items():
        path = DATA / "train" / name
        inputs[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        with Image.open(path) as image:
            for label, boxes in groups.items():
                for box in boxes:
                    crop = image.crop(box).convert("L").resize((SIDE, SIDE), Image.Resampling.BOX)
                    for angle in range(4):
                        patch = np.rot90(np.asarray(crop), angle)
                        samples[label].extend([patch, np.fliplr(patch)])
    return dict(inputs=inputs, annotations_sha256=hashlib.sha256(SEEDS.read_bytes()).hexdigest(),
                **{key: features(np.stack(batch)).tolist() for key, batch in samples.items()})


def detect(image, model):
    hits = []
    for stride in (10, 15, 20):
        w, h = image.width // stride, image.height // stride
        pixels = np.asarray(image.convert("L").resize((w, h), Image.Resampling.BOX))
        windows = np.lib.stride_tricks.sliding_window_view(pixels, (SIDE, SIDE))
        x = features(windows)
        similarity = {label: (x @ np.asarray(model[label], dtype="float32").T).max(axis=1)
                      for label in ("positive", "negative")}
        pos, neg = similarity["positive"], similarity["negative"]
        # Similarity and margin are evidence scores, not calibrated probabilities.
        quality = pos - 0.5 * neg
        for i in np.flatnonzero((pos >= 0.6) & (pos > neg) & (quality >= 0.36)):
            row, col = np.unravel_index(i, windows.shape[:2])
            box = [float(col * image.width / w), float(row * image.height / h),
                   float((col + SIDE) * image.width / w), float((row + SIDE) * image.height / h)]
            hits.append((float(quality[i]), box, float(pos[i])))
    kept = []
    for _, box, score in sorted(hits, reverse=True):
        if all(iou(box, other) < 0.25 for other, _ in kept):
            kept.append((box, score))
        if len(kept) >= 8:
            break
    return kept


def iou(a, b):
    def area(box):
        return (box[2] - box[0]) * (box[3] - box[1])
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return overlap / (area(a) + area(b) - overlap)


def infer_scene(binding):
    weights = (ROOT / "demo/local/baseline/model.json").read_bytes()
    version = "patch-knn-" + hashlib.sha256(weights).hexdigest()[:12]
    image = read_scene(DATA, binding)
    return document(binding, version, detect(image, json.loads(weights)))


def run():
    output = ROOT / "demo/local/baseline"
    output.mkdir(exist_ok=True)
    model = fit()
    weights = json.dumps(model, sort_keys=True).encode()
    (output / "model.json").write_bytes(weights)
    for scene, binding in json.loads(INDEX.read_bytes()).items():
        start = time.perf_counter()
        doc = infer_scene(binding)
        print(scene, doc["model_version"], len(doc["predictions"]), round(time.perf_counter()-start, 3), "s")
        (output / (scene + ".json")).write_text(json.dumps(doc, indent=2))


if __name__ == "__main__":
    run()
