import io
import json
import math
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import benchmark as bench
import cv2
import numpy as np
from detector import (
    LEGACY_PAD_CLASS,
    PAD_CLASSES,
    convert,
    decode,
    letterbox,
    square_crop,
)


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
        self.assertIsNone(boxes[0]["class_id"])
        self.assertEqual(boxes[0]["class_name"], LEGACY_PAD_CLASS)
        self.assertNotEqual(boxes[0]["class_id"], 0)
        self.assertNotEqual(boxes[0]["class_name"], PAD_CLASSES[0])
        self.assertEqual(decode(raw * 0, "pad", 32, (1, 0, 0), (32, 32)), [])
        with self.assertRaises(ValueError):
            decode(np.zeros((1, 300, 6)), "bag", 32, (1, 0, 0), (32, 32))

    def test_two_class_pad_shapes_and_argmax(self):
        ncnn_raw = np.zeros((6, 21), np.float32)
        # Anchor 0: landing_base (class 0)
        ncnn_raw[:, 0] = [16, 16, 20, 12, 0.9, 0.05]
        # Anchor 1: takeoff_base only (class 0 is 0.0, class 1 is 0.85)
        ncnn_raw[:, 1] = [10, 10, 8, 6, 0.0, 0.85]
        # Anchor 2: both classes > conf, argmax picks takeoff_base (class 1)
        ncnn_raw[:, 2] = [24, 24, 8, 8, 0.65, 0.8]

        litert_raw = ncnn_raw[None].copy()
        litert_raw[0, :4, :] /= 32.0

        expected = [
            {
                "xyxy": [12.0, 4.0, 52.0, 28.0],
                "score": 0.9,
                "class_id": 0,
                "class_name": "landing_base",
            },
            {
                "xyxy": [12.0, 0.0, 28.0, 10.0],
                "score": 0.85,
                "class_id": 1,
                "class_name": "takeoff_base",
            },
            {
                "xyxy": [40.0, 24.0, 56.0, 32.0],
                "score": 0.8,
                "class_id": 1,
                "class_name": "takeoff_base",
            },
        ]
        for raw, norm in (
            (ncnn_raw, False),
            (ncnn_raw.T, False),
            (litert_raw, True),
            (np.swapaxes(litert_raw, 1, 2), True),
        ):
            boxes = decode(raw, "pad", 32, (0.5, 0, 8), (32, 64), normalized=norm)
            self.assertEqual(len(boxes), 3)
            for got, want in zip(boxes, expected):
                self.assertEqual(got["class_id"], want["class_id"])
                self.assertEqual(got["class_name"], want["class_name"])
                self.assertIs(type(got["class_id"]), int)
                self.assertIs(type(got["score"]), float)
                np.testing.assert_allclose(got["xyxy"], want["xyxy"], atol=1e-6)
                self.assertAlmostEqual(got["score"], want["score"], places=6)
            json.dumps(boxes, allow_nan=False)

    def test_two_class_pad_class_aware_nms(self):
        raw = np.zeros((6, 21), np.float32)
        # Overlapping landing_base pair -> keep higher score (0.92)
        raw[:, 0] = [16, 16, 12, 12, 0.92, 0.01]
        raw[:, 1] = [16, 16, 12, 12, 0.75, 0.01]
        # Identical box as takeoff_base (IoU=1.0 across classes) -> MUST keep!
        raw[:, 2] = [16, 16, 12, 12, 0.02, 0.88]
        # Overlapping duplicate takeoff_base -> suppress lower score (0.60)
        raw[:, 3] = [16, 16, 12, 12, 0.02, 0.60]
        # Separate landing_base -> kept last by descending global score
        raw[:, 4] = [4, 4, 6, 6, 0.70, 0.01]

        boxes = decode(raw, "pad", 32, (1, 0, 0), (32, 32))
        self.assertEqual(
            [(b["class_id"], b["class_name"]) for b in boxes],
            [(0, "landing_base"), (1, "takeoff_base"), (0, "landing_base")],
        )
        np.testing.assert_allclose([b["score"] for b in boxes], [0.92, 0.88, 0.70])
        np.testing.assert_allclose(boxes[0]["xyxy"], boxes[1]["xyxy"])

    def test_invalid_heads_and_bag_shapes(self):
        raw_bag = np.zeros((6, 21), np.float32)
        raw_bag[:, 0] = [16, 16, 12, 6, 0.9, 0.0]
        bag_ncnn = decode(raw_bag, "bag", 32, (1, 0, 0), (32, 32))
        raw_bag_lite = raw_bag[None].copy()
        raw_bag_lite[0, :4, :] /= 32.0
        bag_lite = decode(raw_bag_lite, "bag", 32, (1, 0, 0), (32, 32), normalized=True)
        self.assertEqual(len(bag_ncnn), 1)
        np.testing.assert_allclose(
            bag_ncnn[0]["xywhr"], bag_lite[0]["xywhr"], atol=1e-6
        )
        np.testing.assert_allclose(
            bag_ncnn[0]["corners"], bag_lite[0]["corners"], atol=1e-5
        )

        for bad in (
            (np.zeros((1, 300, 6), np.float32), "pad", 32),
            (np.zeros((1, 300, 6), np.float32), "bag", 32),
            (np.zeros((4, 21), np.float32), "pad", 32),
            (np.zeros((7, 21), np.float32), "pad", 32),
            (np.zeros((5, 21), np.float32), "bag", 32),
            (np.zeros((7, 21), np.float32), "bag", 32),
            (np.zeros((2, 6, 21), np.float32), "pad", 32),
            (np.full((6, 21), np.nan, np.float32), "pad", 32),
            (np.zeros((6, 21), np.float32), "other", 32),
            (np.zeros((6, 21), np.float32), "pad", 30),
        ):
            with self.assertRaises(ValueError):
                decode(bad[0], bad[1], bad[2], (1, 0, 0), (32, 32))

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

    def test_only_explicit_filter_can_select_a_design(self):
        self.pad.boxes[0].update(class_id=0, class_name="landing_base")
        self.pad.boxes.append(
            {"xyxy": [10, 10, 60, 60], "class_id": 1, "class_name": "takeoff_base"}
        )
        unfiltered = bench.Pipeline(args("pad"), {"pad": self.pad})
        self.assertEqual(unfiltered(self.frame, 1, 0)["pad_status"], "ambiguous")
        run = bench.Pipeline(
            args("tracked", "--pad-class", "takeoff_base"), self.models
        )
        row = run(self.frame, 1, 0)
        self.assertEqual(row["pad"]["boxes"], self.pad.boxes)
        self.assertEqual(row["pad_class_id"], 1)
        self.assertEqual(row["pad_class_name"], "takeoff_base")
        with patch.object(bench, "track", return_value=row["pad_box"]):
            tracked = run(self.frame, 2, 1)
        self.assertEqual(tracked["pad_class_id"], 1)
        self.assertEqual(tracked["pad_status"], "tracked")

    def test_filter_rejects_legacy_even_without_boxes(self):
        self.pad.classes = ("pad",)
        self.pad.boxes.clear()
        run = bench.Pipeline(
            args("pad", "--pad-class", "landing_base"), {"pad": self.pad}
        )
        with self.assertRaisesRegex(ValueError, "Legacy"):
            run(self.frame, 1, 0)


if __name__ == "__main__":
    unittest.main()
