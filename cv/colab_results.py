"""Read a local Colab export. Never deserialize PyTorch in the web service."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from cv.predict import document

RESULTS = Path(__file__).resolve().parents[1] / "demo/local/yolo-v1"
PYTHON = RESULTS.parent / "yolo-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
# Each live source pins the reviewed checkpoint and its original inference size.
MODELS = {
    "final": ("e8792464f7a4d59c7a2bb468e4b09c36824c2d4dac96e9221415fc28989d5560", 960),
    "v1": ("613723bb7abe94b590c43fd48f390c99bbae4f49ca7cceac540478ec9ffff181", 640),
    "v2": ("12bda0e36412f79b7e8e674f24d8826e3419afcbbbea259725431ac4085725a9", 960),
}
SOURCES = {"live_final": "final", "yolo_final": "final",
           "yolo": "v1", "live": "v1", "yolo2": "v2", "live2": "v2"}


FINAL = json.loads(Path(__file__).with_name("final").joinpath("summary.json").read_bytes())


GALLERY = json.loads(Path(__file__).with_name("final").joinpath("gallery.json").read_bytes())


def gallery_image(sample):
    path = directory("final") / "gallery" / Path(sample["name"]).name
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != sample["sha256"]:
        raise ValueError("Training image mismatch")
    return content


def gallery_samples():
    if (GALLERY["weights_sha256"] != FINAL["best_sha256"]
            or GALLERY["dataset_sha256"] != FINAL["dataset_sha256"]):
        return []
    try:
        for sample in GALLERY["samples"]:
            gallery_image(sample)
    except (OSError, ValueError):
        return []
    return GALLERY["samples"]


def final_artifact(name):
    """Only serve the reviewed export, including its unmodified empty predictions."""
    expected = FINAL["artifacts"][name]
    data = (directory("final") / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected final artifact: {name}")
    return data


def directory(version):
    if version not in MODELS:
        raise ValueError("Unknown model")
    return RESULTS.parent / ("yolo-" + version)


def read_result(scene, binding, folder=RESULTS, *, predictions=None, version=None):
    predictions = predictions or folder
    training = json.loads((folder / "training.json").read_bytes())
    digest = hashlib.sha256((folder / "best.pt").read_bytes()).hexdigest()
    raw = json.loads((predictions / f"{scene}.raw.json").read_bytes())
    if version is not None:
        expected_digest, size = MODELS[version]
        params = raw["params"]
        if (digest != expected_digest or params["imgsz"] != size or params["conf"] != 0.25
                or params["iou"] != 0.5 or params["max_det"] != 64):
            raise ValueError("Unexpected checkpoint or prediction settings")
    if (training["base"] != "yolo11n.pt" or training["best_sha256"] != digest
            or raw["weights_sha256"] != digest or raw["image"] != binding):
        raise ValueError("Model or scene mismatch")
    rows = raw["xyxy_conf_cls"]
    if (raw["status"] != ("OK" if rows else "NO_PREDICTION")
            or any(len(r) != 6 or r[5] != 0 for r in rows)):
        raise ValueError("Invalid inference record")
    expected = document(binding, "YOLO11n-" + digest[:12], [(r[:4], r[4]) for r in rows])
    payload = (predictions / f"{scene}.json").read_bytes()
    if len(payload) > 1048576 or json.loads(payload) != expected:
        raise ValueError("Prediction disagrees with raw detections")
    return payload


def saved(scene, binding, version):
    folder = directory(version)
    if version == "final":
        for name in ("training.json", f"{scene}.raw.json", f"{scene}.json"):
            final_artifact(name)
    return read_result(scene, binding, folder, version=version)


def available(scene, binding, version="v1"):
    try:
        saved(scene, binding, version)
    except (OSError, KeyError, TypeError, IndexError, ValueError):
        return False
    return True


def marker(version):
    return RESULTS.parent / "yolo-env" / (".ready" if version == "v1" else ".ready-" + version)


def trusted(version):
    folder = directory(version)
    return (PYTHON.is_file() and (folder / "best.pt").is_file()
            and hashlib.sha256((folder / "best.pt").read_bytes()).hexdigest() == MODELS[version][0]
            and (folder / "training.json").is_file())


def live_ready(version="v1"):
    path = marker(version)
    return path.is_file() and path.read_bytes() == MODELS[version][0].encode() and trusted(version)


def infer(scene, binding, session, version="v1"):
    folder = directory(version)
    if not trusted(version):
        raise ValueError("Local YOLO environment or weights unavailable")
    out = session / "predictions"
    env = dict(os.environ, YOLO_CONFIG_DIR=str(RESULTS.parent / "yolo-config"),
               YOLO_AUTOINSTALL="false", ULTRALYTICS_SAFE_LOAD="true",
               YOLO_OFFLINE="true", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4")
    with (session / "inference.log").open("wb") as log:
        subprocess.run([str(PYTHON), "-I", "-B", str(Path(__file__).with_name("predict.py")),
                        str(folder / "best.pt"), str(out), "--scene", scene,
                        "--imgsz", str(MODELS[version][1])],
                       cwd=session, env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=90)
    return read_result(scene, binding, folder, predictions=out, version=version)


def verify(version="v1"):
    """Enable the local source only after both scene inferences succeed."""
    if not trusted(version):
        raise ValueError(f"Install the {version} weights and yolo-env first")
    index = json.loads((RESULTS.parents[1] / "engine/CV_HANDOFF/massgis.json").read_bytes())
    with TemporaryDirectory(dir=RESULTS.parent) as tmp:
        for scene, binding in index.items():
            ref = json.loads(saved(scene, binding, version))["predictions"]
            session = Path(tmp) / scene
            session.mkdir()
            try:
                local = json.loads(infer(scene, binding, session, version))["predictions"]
            except subprocess.SubprocessError:
                print((session / "inference.log").read_text(errors="replace"))
                raise
            print(scene, "Colab", len(ref), "local", len(local))
            if len(ref) != len(local):
                raise ValueError("Detection counts disagree")
            if local:
                pairs = list(zip(ref, local))
                pixels = max(abs(x-y) for a,b in pairs for x,y in zip(a["values"], b["values"]))
                score = max(abs(a["confidence"]-b["confidence"]) for a,b in pairs)
                print("Max change in pixels", pixels, "in score", score)
                if pixels > 1 or score > 0.01:
                    raise ValueError("CPU predictions diverge from the Colab export")
    marker(version).write_text(MODELS[version][0])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", choices=MODELS, default="v1")
    verify(parser.parse_args().version)
