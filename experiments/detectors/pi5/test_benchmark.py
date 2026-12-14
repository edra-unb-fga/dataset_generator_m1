import io
import json
import math
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import benchmark as bench
import cv2
import numpy as np
from detector import convert, decode, letterbox, square_crop


class Fixture:
    def __init__(self, boxes):
        self.boxes = boxes
        self.hashes = {}
        self.calls = []

    def __call__(self, frame, origin=(0, 0)):
        self.calls.append((frame, origin))
        return {"boxes": self.boxes}


def args(mode, *extra):
    return bench.parse(
        ["--mode", mode, "--pad", "a", "--bag", "b", "--output", "unused", *extra]
    )


class Geometry(unittest.TestCase):
    def test_letterbox(self):
        frame = np.full((5, 8, 3), (1, 2, 3), np.uint8)
        rgb, warp = letterbox(frame, 8)
        self.assertEqual(warp, (1, 0, 1))
        expected = np.full((8, 8, 3), 114, np.float32)
        expected[1:6] = (3, 2, 1)
        np.testing.assert_array_equal(rgb, expected / 255)

    def test_pad(self):
        raw = np.zeros((1, 5, 21), np.float32)
        raw[0, :, :2] = np.array([[16, 16, 20, 12, 0.9], [16, 16, 20, 12, 0.8]]).T
        boxes = decode(raw, "pad", 32, (0.5, 0, 8), (32, 64))
        self.assertEqual(len(boxes), 1)
        self.assertEqual(boxes[0]["xyxy"], [12, 4, 52, 28])
        self.assertEqual(decode(raw * 0, "pad", 32, (1, 0, 0), (32, 32)), [])
        with self.assertRaises(ValueError):
            decode(np.zeros((1, 300, 6)), "bag", 32, (1, 0, 0), (32, 32))

    def test_crop_and_obb(self):
        crop, info = square_crop(np.ones((30, 30, 3), np.uint8), [0, 0, 20, 10], 0.3)
        self.assertEqual(info["padding_ltrb"], [6, 11, 0, 0])
        self.assertEqual(crop[11, 6, 0], 1)
        self.assertEqual(crop[10, 6, 0], 114)
        raw = np.zeros((21, 6), np.float32)
        raw[:3] = [
            [0.5, 0.5, 0.5, 0.125, 0.9, 0],
            [0.5, 0.5, 0.5, 0.125, 0.8, math.pi],
            [0.5, 0.5, 0.5, 0.125, 0.7, math.pi / 2],
        ]
        boxes = decode(
            raw, "bag", 32, (1, 0, 0), crop.shape, info["origin"], normalized=True
        )
        self.assertEqual(len(boxes), 2)
        np.testing.assert_allclose(
            boxes[0]["corners"], [[2, 7], [2, 3], [18, 3], [18, 7]]
        )
        np.testing.assert_allclose(
            boxes[1]["corners"], [[8, -3], [12, -3], [12, 13], [8, 13]], atol=1e-5
        )

    def test_quantization(self):
        for dtype, zero in ((np.int8, -128), (np.uint8, 0)):
            detail = {"dtype": dtype, "quantization": (1 / 255, zero)}
            q = convert(np.array([-1, 0, 0.5, 1, 2]), detail, True)
            np.testing.assert_array_equal(q.astype(int) - zero, [0, 0, 128, 255, 255])
            np.testing.assert_allclose(
                convert(q, detail, False), [0, 0, 128 / 255, 1, 1]
            )


class Capture:
    def __init__(self):
        self.frames = iter([np.zeros((24, 32, 3), np.uint8) for _ in range(4)])

    def read(self):
        frame = next(self.frames, None)
        return frame is not None, frame

    def isOpened(self):
        return True

    def get(self, key):
        return 30

    def release(self):
        pass


class Modes(unittest.TestCase):
    def setUp(self):
        self.pad = Fixture([{"xyxy": [20, 20, 80, 80]}])
        self.bag = Fixture([{"score": 0.8}])
        self.models = {"pad": self.pad, "bag": self.bag}
        self.frame = np.random.default_rng(5).integers(
            0, 256, (100, 100, 3), dtype=np.uint8
        )

    def test_full(self):
        with ThreadPoolExecutor(2) as pool:
            for mode in ("pad", "bag", "parallel", "serial"):
                a = args(mode)
                run = bench.Pipeline(
                    a, {key: self.models[key] for key in a.tasks}, pool
                )
                row = run(self.frame, 1, 0)
                self.assertEqual(row["fresh_pair"], mode in ("parallel", "serial"))
                for key in a.tasks:
                    self.assertIs(self.models[key].calls[-1][0], self.frame)

    def test_empty_dual_inference(self):
        run = bench.Pipeline(args("serial"), {"pad": Fixture([]), "bag": Fixture([])})
        row = run(self.frame, 1, 0)
        self.assertTrue(row["dual_inference"])
        self.assertFalse(row["fresh_pair"])

    def test_cascade(self):
        run = bench.Pipeline(args("fresh"), self.models)
        self.assertTrue(run(self.frame, 1, 0)["fresh_pair"])
        self.assertEqual(self.bag.calls[0][1], [8, 8])
        self.pad.boxes *= 2
        self.assertEqual(run(self.frame, 2, 1)["pad_status"], "ambiguous")
        self.pad.boxes.clear()
        self.assertEqual(run(self.frame, 3, 2)["pad_status"], "missing")
        self.assertEqual(len(self.bag.calls), 1)

    def test_tracking(self):
        run = bench.Pipeline(args("tracked", "--every", "4"), self.models)
        run(self.frame, 1, 0)
        row = run(np.roll(self.frame, 2, axis=1), 2, 50000000)
        self.assertEqual(row["pad_status"], "tracked")
        self.assertAlmostEqual(row["pad_box"][0], 22, delta=0.3)
        self.assertFalse(row["fresh_pair"])
        self.assertEqual(row["pad_age_ms"], 50)
        self.assertEqual(run(self.frame, 3, 201000000)["pad_status"], "fresh")
        self.assertIsNone(run(self.frame * 0, 4, 220000000)["bag"])
        self.assertEqual(run(self.frame, 5, 250000000)["pad_status"], "fresh")

    def test_overwrites(self):
        source = bench.Latest(Capture(), False, 1e9)
        source.read()
        self.assertEqual(source.take()[0], 4)
        self.assertEqual(source.drops, 3)
        self.assertIsNone(source.take())

    @patch.object(cv2, "VideoCapture", return_value=Capture())
    def test_jsonl(self, cap):
        sink = io.StringIO()
        summary = bench.measure(
            args("serial", "--source", "clip", "--warmup", "0"), self.models, None, sink
        )
        header, *frames, footer = map(json.loads, sink.getvalue().splitlines())
        self.assertEqual(footer, summary)
        self.assertEqual(header["fps"], 30)
        self.assertEqual(len(frames) + summary["drops"], 4)
        self.assertEqual(summary["fresh_pairs"], len(frames))
        self.assertTrue(all(row["latency_ms"] >= row["age_ms"] for row in frames))


if __name__ == "__main__":
    unittest.main()
