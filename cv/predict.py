"""Convert original-pixel detector outputs to the existing file prediction contract."""
from pathlib import Path
import hashlib
import io
import json
from time import perf_counter
from datetime import datetime, timezone

from PIL import Image


def read_scene(folder, binding):
    data = (Path(folder) / (binding["image_id"] + ".png")).read_bytes()
    if hashlib.sha256(data).hexdigest() != binding["png_sha256"]:
        raise ValueError("Image digest mismatch")
    image = Image.open(io.BytesIO(data))
    if list(image.size) != binding["size_wh"] or image.format != "PNG":
        raise ValueError("Unexpected image size or type")
    return image.convert("RGB")


def document(binding, version, detections):
    width, height = binding["size_wh"]
    predictions = []
    for i, (box, score) in enumerate(detections):
        x, y, right, bottom = box
        if not (0 <= x < right <= width and 0 <= y < bottom <= height and 0 <= score <= 1):
            raise ValueError("Invalid detection")
        predictions.append(dict(prediction_id=f"region-{i}", class_name="entrance_region",
                                geometry_type="bbox_xyxy", values=list(box), confidence=score))
    if len(predictions) > 64:
        raise ValueError("Over 64 detections")
    return dict(schema_version="1.0", building_id=binding["building"], image_id=binding["image_id"],
                image_sha256=binding["png_sha256"], image_width=width, image_height=height,
                pixel_convention="edge_xy", coordinate_frame="original",
                model_version=version, predictions=predictions)


def predict(weights, folder, index, output, conf=0.25, imgsz=640):
    import ultralytics
    from ultralytics import YOLO
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    params = dict(imgsz=imgsz, conf=conf, iou=0.5, max_det=64, verbose=False)
    meta = dict(weights_sha256=hashlib.sha256(Path(weights).read_bytes()).hexdigest(),
                ultralytics=ultralytics.__version__, params=params,
                utc=datetime.now(timezone.utc).isoformat())
    model = YOLO(str(weights))
    if model.task != "detect" or model.names != {0: "entrance_region"}:
        raise ValueError("Wrong model. Expected a single entrance_region class.")
    for scene, binding in index.items():
        evidence = dict(meta, image=binding)
        try:
            image = read_scene(folder, binding)
            start = perf_counter()
            result, = model.predict(source=image, **params)
            evidence["seconds"] = perf_counter() - start
            if result.orig_shape != (image.height, image.width) or result.boxes is None:
                raise ValueError("Detector did not return original-pixel boxes")
            rows = result.boxes.data.cpu().tolist()
            evidence["xyxy_conf_cls"] = rows
            if any(len(row) != 6 or row[5] != 0 for row in rows):
                raise ValueError("Unexpected detector output")
            version = "YOLO11n-" + meta["weights_sha256"][:12]
            doc = document(binding, version, [(r[:4], r[4]) for r in rows])
            evidence["status"] = "OK" if rows else "NO_PREDICTION"
            (output / (scene + ".json")).write_text(json.dumps(doc, indent=2, allow_nan=False))
            print(scene, evidence["status"], len(rows))
        except Exception as exc:
            evidence["status"] = "ERROR"
            evidence["error"] = str(exc)
            raise
        finally:
            (output / (scene + ".raw.json")).write_text(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    import argparse, sys
    parser = argparse.ArgumentParser()
    parser.add_argument("weights", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--scene", choices=("U4", "U5", "LAMONT", "HALLS", "sever", "university", "harvard",
                                           "lehman","matthews","straus","widener","houghton"))
    parser.add_argument("--imgsz", type=int, default=640)
    args = parser.parse_args()
    demo = Path(__file__).resolve().parents[1] / "demo"
    if args.scene and args.scene not in ("U4","U5","LAMONT"):
        root = demo / "guide_scenes"
        halls = json.loads((root / "index.json").read_bytes())
        scenes = halls if args.scene == "HALLS" else {args.scene: halls[args.scene]}
        predict(args.weights, root, scenes, args.output, args.conf, args.imgsz)
        sys.exit(0)
    index = json.loads((demo / "engine/CV_HANDOFF/massgis.json").read_bytes())
    if args.scene == 'LAMONT':
        root = demo / 'lamont'
        info = json.loads((root / 'binding.json').read_bytes())
        predict(args.weights, root, {'LAMONT': info}, args.output, args.conf, args.imgsz)
        sys.exit(0)
    if args.scene:
        index = {args.scene: index[args.scene]}
    predict(args.weights, demo / "local/massgis", index, args.output, args.conf, args.imgsz)
