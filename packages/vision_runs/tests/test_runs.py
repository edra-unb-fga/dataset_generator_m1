import json
import tempfile
import unittest
from pathlib import Path

from vision_runs import compare, digest, receipt, replay, snapshot
from vision_runs.train import verify


class Runs(unittest.TestCase):
    def setUp(self):
        self.a = {"id": "a", "sha256": "a" * 64, "group": "one", "split": "val"}
        self.b = {"id": "b", "sha256": "b" * 64, "group": "two", "split": "train"}
        self.rows = [
            {
                "id": "a",
                "detections": [{"class": 0, "box": [0, 0, 0.5, 0.6], "score": 0.4}],
            },
            {"id": "b", "detections": []},
        ]
        self.ds = snapshot("detect", ["target"], [self.b, self.a])

    def test_single_pass_inputs_preserve_coverage(self):
        dataset = snapshot("detect", ["target"], iter([self.b, self.a]))
        self.assertEqual(dataset, self.ds)
        run = receipt(dataset, "c" * 64, {}, reversed(self.rows))
        self.assertEqual(run["predictions"], self.rows)
        self.assertEqual(replay(dataset, run)["images"], 2)

    def test_class_map_requires_names(self):
        for invalid in ("bag", [""], [1], ["bag", "bag"]):
            with self.assertRaises(ValueError):
                snapshot("detect", invalid, [self.a])

    def test_overlap(self):
        for change in [{"group": "one"}, {"sha256": "a" * 64}, {"id": "a"}]:
            with self.assertRaises(ValueError):
                snapshot("detect", ["target"], [self.a, self.b | change])

    def test_coverage(self):
        for rows in [self.rows[:1], self.rows * 2]:
            with self.assertRaises(ValueError):
                receipt(self.ds, "c" * 64, {}, rows)

    def test_replay(self):
        r = receipt(self.ds, "c" * 64, {}, self.rows)
        self.assertEqual(replay(self.ds, r)["empty"], 1)
        self.assertEqual(compare(self.ds, r, r, 0.5)[0]["empty"], 2)
        with self.assertRaises(ValueError):
            replay(self.ds, r | {"settings": {"different": 1}})

    def test_obb(self):
        d = snapshot("obb", ["target"], [self.a, self.b])
        box = self.rows[0]["detections"][0]
        box["box"] = [-0.1, 0, 1, 0, 1, 1, 0, 1]
        receipt(d, "c" * 64, {}, self.rows)
        box["box"] = [0, 0, 1, 1, 0, 1, 1, 0]
        with self.assertRaises(ValueError):
            receipt(d, "c" * 64, {}, self.rows)

    def test_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for row in [self.a, self.b]:
                for folder, suffix in [("images", ".jpg"), ("labels", ".txt")]:
                    path = root / folder / row["split"] / (row["id"] + suffix)
                    path.parent.mkdir(parents=True)
                    path.write_bytes(row["id"].encode() if folder == "images" else b"")
                    row["sha256" if folder == "images" else "labels_sha256"] = digest(
                        path
                    )
                row["truth"] = "negative"
            (root / "snapshot.json").write_text(
                json.dumps(snapshot("detect", ["target"], [self.a, self.b]))
            )
            verify(root)
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify(root)
