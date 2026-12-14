import io
import unittest

import numpy as np
from PIL import Image
from score import angle, overlap, poly, truth
from stage import field_image


class Edge(unittest.TestCase):
    def test_uniform_inset(self):
        data = io.BytesIO()
        Image.new("RGB", (640, 360), "black").save(data, "PNG")
        for _ in range(2):
            data.seek(0)
            im = Image.open(io.BytesIO(field_image(data)))
            self.assertEqual(im.getpixel((600, 30)), (117, 117, 117))
            self.assertEqual(im.getpixel((60, 30)), (0, 0, 0))

    def test_pixel_coordinates(self):
        a = truth("0 .5 .5 .5 .5", (100, 200))
        b = poly([50, 25, 150, 75])
        self.assertEqual(overlap(a, b), 1)
        self.assertAlmostEqual(overlap(a, poly([100, 25, 200, 75])), 1 / 3)
        self.assertEqual((angle(a) - angle(np.roll(b, 1, axis=0))) % 180, 0)


class Kit(unittest.TestCase):
    def test_export_identity(self):
        import json
        import tempfile
        import zipfile
        from pathlib import Path

        from package_pi import build
        from vision_runs import digest, identity, snapshot

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for task, size in [("pad", 256), ("pad", 192), ("bag", 192)]:
                samples = [
                    {"id": "a", "group": "one", "sha256": "a" * 64, "split": "train"}
                ]
                data = snapshot("detect" if task == "pad" else "obb", [task], samples)
                (root / f"{task}.json").write_text(json.dumps(data))
                for fmt, bits in [("ncnn", 32), ("litert", 8)]:
                    model = root / f"models/{fmt}{bits}_{size}" / task
                    model.mkdir(parents=True)
                    hashes = {}
                    for name in (
                        ["model.bin", "model.param"] if bits == 32 else ["model.tflite"]
                    ):
                        (model / name).write_bytes(b"fixture")
                        hashes[name] = digest(model / name)
                    spec = {
                        "settings": {
                            "format": fmt,
                            "quantize": bits,
                            "imgsz": size,
                            "data": "private",
                        },
                        "hashes": hashes,
                        "dataset_sha256": data["dataset_sha256"],
                        "int8_tensors": 1,
                        "calibration": identity(samples),
                    }
                    record = model / "record.json"
                    record.write_text(json.dumps(spec))
            build(root)
            with zipfile.ZipFile(root / "pi5-kit.zip") as z:
                self.assertIsNone(z.testzip())
            spec["calibration"] = "0" * 64
            record.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "Calibration"):
                build(root)
