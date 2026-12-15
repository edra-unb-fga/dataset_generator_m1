import io
import unittest

import numpy as np
from PIL import Image
from score import angle, overlap, poly, truth
from stage import field_image


class Edge(unittest.TestCase):
    def test_restore_designs_without_reordering(self):
        from pad_designs import relabel

        a, b = [0.2, 0.3, 0.1, 0.1], [0.8, 0.7, 0.1, 0.1]
        raw = b"0 .2 .3 .1 .1\n0 .8 .7 .1 .1"
        self.assertEqual(relabel(raw, [(1, a), (0, b)]), b"1" + raw[1:])
        self.assertEqual(relabel(b"", []), b"")
        for objects in [[(1, b), (0, a)], [(1, a)], [(2, a), (0, b)]]:
            with self.assertRaises(ValueError):
                relabel(raw, objects)

    def test_wrong_design_is_not_a_match(self):
        import zipfile

        from score import evaluate

        with zipfile.ZipFile(io.BytesIO(), "w") as z:
            z.writestr(
                "pad/snapshot.json", '{"classes":["landing_base","takeoff_base"]}'
            )
            z.writestr("pad/labels/val/a.txt", "1 0.5 0.5 0.5 0.5")
            det = {"xyxy": [25, 25, 75, 75], "score": 0.9}
            rows = {"pad/images/val/a.jpg": {"shape": [100, 100], "full": [det]}}
            with self.assertRaisesRegex(ValueError, "design"):
                evaluate(rows, z, {}, "full")
            det.update(class_id=0, class_name="landing_base")
            wrong = evaluate(rows, z, {}, "full")
            self.assertEqual((wrong["tp"], wrong["fp"]), (0, 1))
            det.update(class_id=1, class_name="takeoff_base")
            self.assertEqual(evaluate(rows, z, {}, "full")["tp"], 1)

    def test_legacy_unknown_design_still_scores_localization(self):
        import zipfile

        from score import evaluate

        with zipfile.ZipFile(io.BytesIO(), "w") as z:
            z.writestr("pad/snapshot.json", '{"classes":["pad"]}')
            z.writestr("pad/labels/val/a.txt", "0 0.5 0.5 0.5 0.5")
            det = {"xyxy": [25, 25, 75, 75], "score": 0.9, "class_id": None}
            rows = {"pad/images/val/a.jpg": {"shape": [100, 100], "full": [det]}}
            self.assertEqual(evaluate(rows, z, {}, "full")["tp"], 1)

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
        import hashlib
        import json
        import tempfile
        import zipfile
        from pathlib import Path

        from package_pi import build
        from vision_runs import digest, identity, snapshot

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for task, size in [("pad", 256), ("pad", 192), ("bag", 192)]:
                with zipfile.ZipFile(root / f"{task}.zip", "w") as archive:
                    archive.writestr(f"{task}.pt", task.encode())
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
                        "classes": [task],
                        "settings": {
                            "format": fmt,
                            "quantize": bits,
                            "imgsz": size,
                            "data": "private",
                        },
                        "hashes": hashes,
                        "checkpoint": hashlib.sha256(task.encode()).hexdigest(),
                        "dataset_sha256": data["dataset_sha256"],
                        "int8_tensors": 1,
                        "calibration": identity(samples),
                    }
                    record = model / "record.json"
                    record.write_text(json.dumps(spec))
            build(root)
            with zipfile.ZipFile(root / "pi5-kit.zip") as z:
                self.assertIsNone(z.testzip())
                self.assertIn(
                    hashlib.sha256(z.read("pi5-kit/models.json")).hexdigest().encode(),
                    z.read("pi5-kit/SHA256SUMS"),
                )
                self.assertEqual(z.getinfo("pi5-kit/models.json").date_time[0], 1980)
            first = digest(root / "pi5-kit.zip")
            build(root)
            self.assertEqual(first, digest(root / "pi5-kit.zip"))
            record.write_text(json.dumps({**spec, "checkpoint": "0" * 64}))
            with self.assertRaisesRegex(ValueError, "Checkpoint"):
                build(root)
            spec["calibration"] = "0" * 64
            record.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, "Calibration"):
                build(root)


class Screen(unittest.TestCase):
    def test_fresh_worker_and_missing_field(self):
        import json
        import tempfile
        import zipfile
        from contextlib import chdir
        from pathlib import Path
        from unittest.mock import patch

        from screen import run

        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            for name in ("pad", "bag", "field"):
                with zipfile.ZipFile(name + ".zip", "w") as z:
                    if name == "field":
                        z.writestr("field.json", '{"sample.jpg":null}')
                        z.writestr("field/sample.jpg", b"mock")
                    else:
                        z.writestr(name + "/images/val/a.jpg", b"mock")

            def verified(root):
                return {}, {"val": [str(root.resolve() / "images/val/a.jpg")]}

            def empty(image):
                return []

            with (
                patch("screen.verify", side_effect=verified),
                patch("screen.cv2.imread", return_value=np.zeros((16, 16, 3))),
            ):
                run(empty, empty, "test")
                self.assertEqual(
                    set(json.loads(Path("results/test-bag.json").read_text())),
                    {"field/sample.jpg", "bag/images/val/a.jpg"},
                )
                Path("field/sample.jpg").unlink()
                with self.assertRaisesRegex(ValueError, "field"):
                    run(empty, empty, "missing")
                self.assertFalse(Path("results/missing-pad.json").exists())


class ExportEvidence(unittest.TestCase):
    def test_no_half_precision_request(self):
        from convert import export

        with self.assertRaisesRegex(ValueError, "precision"):
            export(192, "ncnn", 16)

    def test_ncnn_record_and_mismatched_precision(self):
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from convert import save_record
        from vision_runs import digest

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            binary = folder / "model.bin"
            weights = folder / "start.pt"
            weights.write_bytes(b"checkpoint")
            binary.write_bytes(bytes(4))
            backend = Mock(return_value=np.zeros((5, 756)))
            backend.normalized = False
            backend.files = [folder / "model.param", binary]
            opt = backend.net.opt
            opt.use_fp16_packed = opt.use_fp16_storage = opt.use_fp16_arithmetic = False
            model = SimpleNamespace(
                backend=backend, size=192, task="pad", conf=0.1, iou=0.7, hashes={}
            )
            args = (
                folder,
                model,
                {"format": "ncnn", "quantize": 32},
                {"dataset_sha256": "a" * 64, "classes": ["pad"]},
                weights,
            )
            with patch.dict(
                "sys.modules", {"detector": SimpleNamespace(decode=Mock())}
            ):
                save_record(*args)
                saved = json.loads((folder / "record.json").read_text())
                self.assertEqual(saved["checkpoint"], digest(weights))
                self.assertEqual(saved["runtime"]["raw_shape"], [5, 756])
                self.assertEqual(saved["runtime"]["parity"], "unmeasured")
                opt.use_fp16_arithmetic = True
                with self.assertRaisesRegex(ValueError, "FP16"):
                    save_record(*args)
                opt.use_fp16_arithmetic = False
                binary.write_bytes(bytes.fromhex("476b3001"))
                with self.assertRaisesRegex(ValueError, "FP32"):
                    save_record(*args)
