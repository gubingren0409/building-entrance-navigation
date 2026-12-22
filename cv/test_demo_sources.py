"""Test-only detections. These rows must never be reported as model output."""
import json
import sys
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from cv import colab_results as colab
from cv.predict import predict

with chdir(Path.cwd()):
    from demo import start


class DemoSources(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(start.ROOT / "engine"))
        tmp = self.enterContext(TemporaryDirectory(dir=start.ROOT))
        self.enterContext(patch.object(start, "ROOT", Path(tmp)))
        self.request = dict(scene="U5", start="north", view="C1", user="permit_stairs")
        self.assets = colab.directory("final").parent

    def test_untrusted_version(self):
        doc = json.loads((self.assets / "yolo-final/U5.json").read_bytes())
        doc.update(source="MANUAL", model_version="live_final")
        result = start.calculate(dict(self.request, source="file"), json.dumps(doc).encode())
        self.assertEqual(result["source_label"], "外部 JSON · 未核验")
        self.assertEqual(result["decision"]["status"], "NO_PREDICTION")
        self.assertFalse(result["target"] or result["back"] or result["direct"])

    def test_detector_boundary_control_only(self):
        model = MagicMock(task="detect", names={0: "entrance_region"})

        library = MagicMock(__version__="TEST_INPUT_ONLY")
        library.YOLO.return_value = model
        frame = MagicMock(orig_shape=(938, 1160))
        model.predict.return_value = [frame]

        def simulate(args, **kwargs):
            # Only replace the detector call. Exercise real image checks and JSON exports.
            predict(args[4], self.assets / "massgis", {"U5": start.massgis["U5"]},
                    args[5], imgsz=int(args[-1]))

        self.enterContext(patch.dict(sys.modules, ultralytics=library))
        self.enterContext(patch.object(colab.subprocess, "run", side_effect=simulate))
        self.enterContext(patch.object(colab, "live_ready", return_value=True))
        self.enterContext(patch.object(colab, "trusted", return_value=True))
        self.enterContext(patch.object(start, "image", side_effect=lambda a: self.assets / a["png_member"] if a else None))
        for rows, status in [
            ([[551, 142, 748, 306, 0.73, 0]], "CONTROLLED_DEMO"),
            ([[10, 10, 40, 40, 0.73, 0]], "REJECTED"),
            ([], "NO_PREDICTION"),
        ]:
            frame.boxes.data.cpu.return_value.tolist.return_value = rows
            z = start.calculate(dict(self.request, source="live_final"), None)
            self.assertEqual(z["decision"]["status"], status)
            self.assertEqual(len(z["rows"]), len(rows))
            if rows:
                self.assertEqual(z["rows"][0]["decoded"]["original"], rows[0][:4])
                self.assertEqual(z["rows"][0]["raw"]["confidence"], rows[0][4])
                self.assertTrue(z["rows"][0]["metric"])
            if status == "CONTROLLED_DEMO":
                self.assertTrue(z["comparable"] and z["rows"][0]["wall"])
                self.assertEqual(z["front"][-1], z["back"][0])
                self.assertEqual(z["back"][-1], z["direct"][-1])
            else:
                self.assertFalse(z["target"] or z["back"] or z["direct"])
            print("TEST_INPUT_ONLY", json.dumps(dict(rows=rows, result=z), ensure_ascii=False))
