import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vision_runs import digest, snapshot
from vision_runs.train import mirror_warnings, train, verify


class Training(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.weights = self.root / "start.pt"
        self.weights.write_bytes(b"test")
        self.recipe = self.root / "recipe.json"
        self.out = self.root / "out"
        rows = []
        for split in ("train", "val"):
            img = self.root / "images" / split / (split + ".jpg")
            label = self.root / "labels" / split / (split + ".txt")
            for f in (img, label):
                f.parent.mkdir(parents=True)
            img.write_bytes(split.encode())
            label.write_bytes(b"")
            rows.append(
                {
                    "id": split,
                    "split": split,
                    "group": split,
                    "truth": "negative",
                    "sha256": digest(img),
                    "labels_sha256": digest(label),
                }
            )
        data = snapshot("detect", ["pad"], rows)
        (self.root / "snapshot.json").write_text(json.dumps(data))
        self.spec = {
            "dataset": data["dataset_sha256"],
            "checkpoint": digest(self.weights),
            "ultralytics": "fixture",
        }

    def run_recipe(self, args):
        self.recipe.write_text(json.dumps({**self.spec, "args": args}))
        train(self.root, self.weights, self.recipe, self.out)

    def test_warns_when_flips_may_change_labels(self):
        def notes(args, **extra):
            return mirror_warnings({"args": args, **extra})

        self.assertIn("fliplr=0.5", notes({})[0])
        self.assertIn("does not state", notes({"fliplr": 0, "flipud": 0.5})[0])
        self.assertIn("change meaning", notes({}, mirror_safe=False)[0])
        self.assertEqual(notes({"fliplr": 0}, mirror_safe=False), [])
        self.assertEqual(notes({"fliplr": 0.5}, mirror_safe=True), [])
        with self.assertRaisesRegex(ValueError, "mirror_safe"):
            notes({}, mirror_safe="yes")

    def test_rejects_redirected_images(self):
        img = self.root / "images/train/train.jpg"
        other = img.rename(self.root / "elsewhere.jpg")
        try:
            img.symlink_to(other)
        except OSError as error:
            self.skipTest(str(error))
        with self.assertRaisesRegex(ValueError, "symlinks"):
            verify(self.root)

    def test_rejects_recipe_overrides_before_writing(self):
        for args in [
            {"device": "0,1"},
            {"device": ""},
            {"device": True},
            {"device": -1},
            {"device": [0, 1]},
            {"resume": True},
            {"single_cls": True},
            {"classes": [0]},
            {"data": "other.yaml"},
            {"project": "other"},
            {"name": "other"},
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_recipe(args)
            self.assertFalse(self.out.exists())

    def test_png_and_ambiguous_stem(self):
        image = self.root / "images/train/train.jpg"
        png = image.rename(image.with_suffix(".png"))
        self.assertEqual(verify(self.root)[1]["train"], [str(png.resolve())])
        image.write_bytes(b"ambiguous")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            verify(self.root)

    def test_training_rejects_duplicate_content(self):
        path = self.root / "snapshot.json"
        rows = json.loads(path.read_text())["samples"]
        rows.append({**rows[0], "id": "z"})
        path.write_text(json.dumps(snapshot("detect", ["pad"], rows)))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify(self.root)

    def test_failure_trace(self):
        with patch.dict("sys.modules", {"torch": None}), self.assertRaises(ImportError):
            self.run_recipe({})
        status = json.loads((self.out / "status.json").read_text())
        self.assertEqual(status["status"], "failed")
        self.assertIn("import torch", status["traceback"])

    def test_stub_training(self):
        best = self.out / "fit/weights/best.pt"

        callbacks = {}

        def fit(**kwargs):
            callbacks["on_model_save"](
                SimpleNamespace(epoch=3, fitness=0.7, best_fitness=0.7)
            )
            callbacks["on_model_save"](
                SimpleNamespace(epoch=4, fitness=0.6, best_fitness=0.7)
            )
            self.assertEqual(kwargs["device"], 0)
            self.assertEqual(kwargs["data"], str(self.out / "data.yaml"))
            best.parent.mkdir(parents=True)
            best.write_bytes(b"trained")

        model = SimpleNamespace(
            task="detect",
            names={0: "pad"},
            train=fit,
            add_callback=callbacks.__setitem__,
            trainer=SimpleNamespace(best=best, args=SimpleNamespace(device=0)),
        )
        modules = {
            "ultralytics": SimpleNamespace(
                __version__="fixture", YOLO=lambda path: model
            ),
            "torch": SimpleNamespace(
                __version__="fixture", cuda=SimpleNamespace(is_available=lambda: False)
            ),
        }
        with patch.dict("sys.modules", modules):
            self.run_recipe({"device": 0})
        status = json.loads((self.out / "status.json").read_text())
        self.assertEqual(status["status"], "complete")
        self.assertEqual(status["selected_epoch"], 4)
        self.assertEqual(status["adapter"], status["source"]["files"]["train.py"])
        self.assertEqual(status["best_sha256"], digest(best))
