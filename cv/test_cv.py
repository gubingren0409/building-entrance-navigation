"""Run from repository root via python -B -m unittest cv.test_cv."""
import json
from contextlib import chdir
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib

from cv.predict import document
from cv.colab_results import read_result, directory, saved as saved_result
from cv.baseline import DATA, INDEX, detect
from PIL import Image

previous = os.getcwd()
from demo.start import calculate, MAP
from CV_HANDOFF.validate_prediction import validate
from main import run
os.chdir(previous)
SCENES = json.loads(INDEX.read_bytes())


class NavigationTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(INDEX.parents[1]))

    def plan(self, source="file", scene="U5", view="C1", profile="permit_stairs", doc=None):
        return calculate(dict(scene=scene, start="north", source=source, view=view, user=profile),
                         json.dumps(doc).encode())

    def test_binding(self):
        empty = document(SCENES["U5"], "test", [])
        self.assertEqual(validate(empty, "U5"), [])
        for change in (dict(image_id="U5_A"), dict(building_id="way/0"),
                       dict(image_sha256="0"*64), dict(image_width=580)):
            with self.assertRaises(ValueError):
                validate(dict(empty, **change), "U5")
        with self.assertRaises(ValueError):
            validate(empty, "U4")
        with self.assertRaises(ValueError):
            document(SCENES["U5"], "test", [([0, 1, 1161, 10], .5)])

    def test_yolo_evidence(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            model = b"test bytes"
            digest = hashlib.sha256(model).hexdigest()
            binding = SCENES["U5"]
            (folder / "best.pt").write_bytes(model)
            (folder / "training.json").write_text(json.dumps(dict(base="yolo11n.pt", best_sha256=digest)))
            raw = dict(weights_sha256=digest, image=binding, status="NO_PREDICTION", xyxy_conf_cls=[])
            (folder / "U5.raw.json").write_text(json.dumps(raw))
            doc = document(binding, "YOLO11n-" + digest[:12], [])
            payload = json.dumps(doc).encode()
            (folder / "U5.json").write_bytes(payload)
            self.assertEqual(read_result("U5", binding, folder), payload)
            with self.assertRaises(ValueError):
                read_result("U5", SCENES["U4"], folder)
            (folder / "U5.json").write_text(json.dumps(dict(doc, model_version="wrong")))
            with self.assertRaises(ValueError):
                read_result("U5", binding, folder)
            (folder / "U5.json").write_bytes(payload)
            (folder / "best.pt").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                read_result("U5", binding, folder)

    @unittest.skipUnless(set(MAP["yolo_ready"]) == {"U4", "U5"}, "Install Colab export first")
    def test_yolo_navigation(self):
        for scene in ("U4", "U5"):
            payload = read_result(scene, SCENES[scene])
            saved = self.plan("yolo", scene, doc={"ignored": True})
            external = self.plan("file", scene, doc=json.loads(payload))
            self.assertEqual(saved["sha"], hashlib.sha256(payload).hexdigest())
            for key in ("decision", "rows", "target", "back", "direct", "model_version"):
                self.assertEqual(saved[key], external[key])

    @unittest.skipUnless(set(MAP["live_ready"]) == {"U4", "U5"}, "Verify v1 CPU inference first")
    def test_live_navigation(self):
        for scene in ("U4", "U5"):
            live = self.plan("live", scene)
            self.assertEqual(live["image_id"], SCENES[scene]["image_id"])
            self.assertEqual(live["model_version"], "YOLO11n-613723bb7abe")
            self.assertEqual(live["decision"]["source"], "EXTERNAL_UNVERIFIED")
            session = INDEX.parents[2] / "sessions" / live["id"]
            payload = read_result(scene, SCENES[scene], predictions=session / "predictions")
            self.assertEqual(live["sha"], hashlib.sha256(payload).hexdigest())
            if not live["target"]:
                self.assertFalse(live["back"] or live["direct"])

    def test_empty_and_invalid(self):
        empty = document(SCENES["U5"], "test", [])
        for item, status in [(empty, "NO_PREDICTION"), (dict(empty, image_sha256="x"), "INVALID_INPUT")]:
            result = self.plan(doc=item)
            self.assertEqual(result["decision"]["status"], status)
            self.assertFalse(result["back"] or result["target"] or result["direct"])

    @unittest.skipUnless(set(MAP["yolo2_ready"]) == {"U4", "U5"}, "Install v2 export first")
    def test_v2_export(self):
        with self.assertRaises(ValueError):
            read_result("U5", SCENES["U5"], directory("v2"), version="v1")
        for scene, count, status in [("U5", 1, "REJECTED"), ("U4", 0, "NO_PREDICTION")]:
            payload = saved_result(scene, SCENES[scene], "v2")
            result = self.plan("yolo2", scene, doc={"ignored": True})
            self.assertEqual(result["sha"], hashlib.sha256(payload).hexdigest())
            self.assertEqual(len(result["rows"]), count)
            self.assertEqual(result["decision"]["status"], status)
            self.assertIsNone(result["target"])
            self.assertFalse(result["direct"] or result["back"])

    @unittest.skipUnless(set(MAP["live2_ready"]) == {"U4", "U5"}, "Verify v2 CPU inference first")
    def test_live_v2(self):
        for scene in ("U4", "U5"):
            live = self.plan("live2", scene)
            self.assertEqual(live["model_version"], "YOLO11n-12bda0e36412")
            self.assertEqual(live["decision"]["source"], "EXTERNAL_UNVERIFIED")
            session = INDEX.parents[2] / "sessions" / live["id"]
            payload = read_result(scene, SCENES[scene], directory("v2"),
                                  predictions=session / "predictions", version="v2")
            self.assertEqual(live["sha"], hashlib.sha256(payload).hexdigest())
            expected = "REJECTED" if scene == "U5" else "NO_PREDICTION"
            self.assertEqual(live["decision"]["status"], expected)
            self.assertFalse(live["target"] or live["back"] or live["direct"])
            self.assertFalse(live["comparable"])

    @unittest.skipUnless(set(MAP["yolo_final_ready"]) == {"U4", "U5"}, "Install final export first")
    def test_final_export(self):
        from cv.colab_results import FINAL, final_artifact
        for name in FINAL["artifacts"]:
            self.assertTrue(final_artifact(name))
        for scene in ("U4", "U5"):
            result = self.plan("yolo_final", scene, doc={"ignored": True})
            self.assertEqual(result["model_version"], "YOLO11n-e8792464f7a4")
            self.assertEqual(result["decision"]["status"], "NO_PREDICTION")
            self.assertTrue(result["image_available"])
            self.assertFalse(result["rows"] or result["target"] or result["back"] or result["direct"])

    @unittest.skipUnless(set(MAP["live_final_ready"]) == {"U4", "U5"}, "Verify final CPU first")
    def test_final_live(self):
        for scene in ("U4", "U5"):
            local = self.plan("live_final", scene)
            self.assertEqual(local["decision"]["status"], "NO_PREDICTION")
            self.assertEqual(local["model_version"], "YOLO11n-e8792464f7a4")
            self.assertEqual(local["decision"]["source"], "EXTERNAL_UNVERIFIED")
            self.assertFalse(local["comparable"] or local["rows"] or local["back"] or local["direct"])

    @unittest.skipUnless("U5" in MAP["manual_ready"], "Install MassGIS image first")
    def test_manual_region(self):
        a = SCENES["U5"]
        box = dict(image_id=a["image_id"], image_sha256=a["png_sha256"], box=[545,135,756,310])
        result = self.plan("manual", doc=box)
        self.assertEqual(result["model_version"], "manual-region")
        self.assertIsNone(result["rows"][0]["raw"]["confidence"])
        self.assertEqual(result["decision"]["source"], "EXTERNAL_UNVERIFIED")
        self.assertTrue(result["comparable"])
        self.assertAlmostEqual(result["metrics"]["back_m"], 102.23, places=2)
        self.assertAlmostEqual(result["direct_m"], 60.87508, places=4)
        for profile in ("ordinary_visitor", "step_free"):
            denied = self.plan("manual", profile=profile, doc=box)
            self.assertEqual(denied["decision"]["status"], "ACCESS_DENIED")
            self.assertFalse(denied["direct"] or denied["back"])
        self.assertIsNone(self.plan("manual", view="C2", doc=box)["target"])
        for change in (dict(image_id="U4_MA23"), dict(image_sha256="x"),
                       dict(box=[-1,0,30,40]), dict(box=[5,10,5,8])):
            with self.assertRaises(ValueError):
                self.plan("manual", doc=dict(box, **change))

    @unittest.skipUnless("U5" in MAP["manual_examples"], "Install U5 MassGIS image first")
    def test_opening_example(self):
        route = self.plan("manual_example")
        self.assertEqual(route["entrance_source"], "manual_example")
        self.assertEqual(route["model_version"], "manual-region")
        self.assertEqual(route["rows"][0]["raw"]["values"], MAP["manual_examples"]["U5"]["box"])
        self.assertIsNone(route["rows"][0]["raw"]["confidence"])
        self.assertTrue(route["target"] and route["back"] and route["front"] and route["comparable"])
        self.assertAlmostEqual(route["metrics"]["back_m"], 102.23, places=2)
        self.assertFalse(self.plan("manual_example", view="C2")["back"])
        self.assertFalse(self.plan("manual_example", profile="step_free")["target"])
        with self.assertRaises(ValueError):
            self.plan("manual_example", scene="U4")

    @unittest.skipUnless(MAP["gallery"], "Install selected training photos first")
    def test_gallery_matches(self):
        from cv.colab_results import gallery_image
        from io import BytesIO
        self.assertEqual(len(MAP["gallery"]), 3)
        for entry in MAP["gallery"]:
            self.assertTrue(entry["name"].startswith("train/images/"))
            with Image.open(BytesIO(gallery_image(entry))) as photo:
                self.assertEqual(list(photo.size), entry["size"])
            pairs = entry["matches"]
            self.assertEqual(sorted(i for i, _, _ in pairs), list(range(len(entry["detections"]))))
            self.assertEqual(sorted(j for _, j, _ in pairs), list(range(len(entry["labels"]))))
            for i, j, score in pairs:
                x, y, r, b, conf, cls = entry["detections"][i]
                u, v, a, d = entry["labels"][j]
                overlap = max(0, min(r,a)-max(x,u)) * max(0, min(b,d)-max(y,v))
                union = (r-x)*(b-y) + (a-u)*(d-v) - overlap
                self.assertEqual(cls, 0)
                self.assertGreaterEqual(conf, 0.25)
                self.assertGreaterEqual(score, 0.5)
                self.assertAlmostEqual(score, overlap/union, places=4)

    def test_grid_control(self):
        # Geometry-only test: same world extent, twice the pixel resolution.
        doc = document(SCENES["U5"], "geometry-control", [([498, 170, 780, 310], 0.7)])
        result = self.plan(doc=doc)
        self.assertEqual(result["decision"]["source"], "EXTERNAL_UNVERIFIED")
        self.assertEqual(result["target"], run({})["attachment"]["actual_end"])
        self.assertEqual(result["rows"][0]["raw"]["confidence"], 0.7)

    @unittest.skipUnless("U5" in MAP["cv_ready"], "Prepare local images and model first")
    def test_local_detector(self):
        result = self.plan("cv")
        registered = self.plan("registered", view="D1")
        self.assertTrue(result["comparable"])
        self.assertEqual(result["target"], registered["target"])
        self.assertEqual(result["image_id"], "U5_MA23")
        self.assertAlmostEqual(result["metrics"]["back_m"], 102.22795, places=4)
        self.assertTrue(result["model_version"].startswith("patch-knn-"))
        self.assertIsNone(self.plan("cv", view="C2")["target"])
        self.assertIsNone(self.plan("cv", scene="U4")["target"])
        self.assertEqual(self.plan("cv", profile="ordinary_visitor")["decision"]["status"], "ACCESS_DENIED")
        model = json.loads((DATA.parent / "baseline/model.json").read_bytes())
        self.assertEqual(detect(Image.new("L", (960, 960)), model), [])
