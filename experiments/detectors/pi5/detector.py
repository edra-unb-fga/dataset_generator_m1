"""Single-class Ultralytics raw heads, with no training dependencies."""

import hashlib
import math
from pathlib import Path
from time import monotonic_ns

import cv2
import numpy as np


def letterbox(frame, size):
    h, w = frame.shape[:2]
    gain = size / max(h, w)
    nw, nh = max(1, round(w * gain)), max(1, round(h * gain))
    left, top = (size - nw) // 2, (size - nh) // 2
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
    padded = cv2.copyMakeBorder(
        resized,
        top,
        size - nh - top,
        left,
        size - nw - left,
        cv2.BORDER_CONSTANT,
        value=(114,) * 3,
    )
    return cv2.cvtColor(padded, cv2.COLOR_BGR2RGB).astype(np.float32) / 255, (
        gain,
        left,
        top,
    )


def square_crop(frame, box, margin):
    x1, y1, x2, y2 = box
    side = math.ceil(max(x2 - x1, y2 - y1) * (1 + 2 * margin))
    x, y = math.floor((x1 + x2 - side) / 2), math.floor((y1 + y2 - side) / 2)
    h, w = frame.shape[:2]
    l, t, r, b = max(0, -x), max(0, -y), max(0, x + side - w), max(0, y + side - h)
    roi = frame[y + t : y + side - b, x + l : x + side - r]
    crop = cv2.copyMakeBorder(roi, t, b, l, r, cv2.BORDER_CONSTANT, value=(114,) * 3)
    return crop, {"origin": [x, y], "side": side, "padding_ltrb": [l, t, r, b]}


def rotated_iou(a, b):
    _, points = cv2.rotatedRectangleIntersection(a, b)
    if points is None:
        return 0
    intersection = cv2.contourArea(points)
    return intersection / (math.prod(a[1]) + math.prod(b[1]) - intersection)


def decode(
    raw,
    task,
    size,
    transform,
    shape,
    origin=(0, 0),
    conf=0.25,
    iou=0.7,
    normalized=False,
):
    channels = 6 if task == "bag" else 5
    anchors = sum((size // stride) ** 2 for stride in (8, 16, 32))
    if raw.ndim == 3 and raw.shape[0] == 1:
        raw = raw[0]
    if raw.shape == (channels, anchors):
        raw = raw.T
    if raw.shape != (anchors, channels):
        raise ValueError(
            f"Expected {anchors} anchors with {channels} raw channels, got {raw.shape}"
        )
    if not np.isfinite(raw).all():
        raise ValueError("Non-finite output")
    rows = raw[(raw[:, 4] > conf) & (raw[:, 2] > 0) & (raw[:, 3] > 0)].astype(
        np.float32
    )
    gain, left, top = transform
    if normalized:
        rows[:, :4] *= size
    rows[:, :2] -= (left, top)
    rows[:, :4] /= gain
    rows[:, :2] += origin
    if task == "pad":
        rows[:, :2] -= rows[:, 2:4] / 2
        keep = cv2.dnn.NMSBoxes(rows[:, :4].tolist(), rows[:, 4].tolist(), conf, iou)
        result = []
        h, w = shape[:2]
        for x, y, bw, bh, score in rows[
            np.asarray(keep, dtype=int).ravel()[:300]
        ].tolist():
            box = [max(0, x), max(0, y), min(w, x + bw), min(h, y + bh)]
            if box[2] > box[0] and box[3] > box[1]:
                result.append({"xyxy": box, "score": score})
        return result
    result, kept = [], []
    for x, y, w, h, score, angle in rows[
        np.argsort(-rows[:, 4], kind="stable")
    ].tolist():
        rect = ((x, y), (w, h), math.degrees(angle))
        if any(rotated_iou(rect, other) > iou for other in kept):
            continue
        kept.append(rect)
        result.append(
            {
                "xywhr": [x, y, w, h, angle],
                "score": score,
                "corners": cv2.boxPoints(rect).tolist(),
            }
        )
        if len(result) == 300:
            break
    return result


class Ncnn:
    normalized = False

    def __init__(self, path, size, threads):
        import ncnn

        if path.is_dir():
            (path,) = path.glob("*.param")
        self.files = [path, path.with_suffix(".bin")]
        self.ncnn = ncnn
        self.net = ncnn.Net()
        opt = self.net.opt
        opt.num_threads = threads
        opt.use_vulkan_compute = False
        opt.use_fp16_packed = opt.use_fp16_storage = opt.use_fp16_arithmetic = False
        if self.net.load_param(str(path)) or self.net.load_model(str(self.files[1])):
            raise ValueError(f"Cannot load {path}")
        (self.input,) = self.net.input_names()
        (self.output,) = self.net.output_names()

    def __call__(self, rgb):
        chw = np.ascontiguousarray(rgb.transpose(2, 0, 1))
        ex = self.net.create_extractor()
        if ex.input(self.input, self.ncnn.Mat(chw)):
            raise RuntimeError("NCNN input failed")
        code, out = ex.extract(self.output)
        if code:
            raise RuntimeError(f"NCNN extract failed ({code})")
        return np.array(out, copy=True)


def convert(values, detail, encode):
    dtype = detail["dtype"]
    if dtype == np.float32:
        return values
    scale, zero = detail["quantization"]
    if dtype not in (np.int8, np.uint8) or scale <= 0:
        raise ValueError("Expected per-tensor 8-bit quantization or float32 I/O")
    if encode:
        limits = np.iinfo(dtype)
        return np.clip(np.rint(values / scale) + zero, limits.min, limits.max).astype(
            dtype
        )
    return (values.astype(np.float32) - zero) * scale


class Lite:
    normalized = True

    def __init__(self, path, size, threads):
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:
            from tflite_runtime.interpreter import Interpreter
        self.files = [path]
        self.engine = Interpreter(model_path=str(path), num_threads=threads)
        self.engine.allocate_tensors()
        (self.input,) = self.engine.get_input_details()
        (self.output,) = self.engine.get_output_details()
        self.chw = tuple(self.input["shape"]) == (1, 3, size, size)
        if not self.chw and tuple(self.input["shape"]) != (1, size, size, 3):
            raise ValueError(
                f"Expected batch-one {size} RGB, NCHW or NHWC, got {self.input['shape']}"
            )

    def __call__(self, rgb):
        if self.chw:
            rgb = np.ascontiguousarray(rgb.transpose(2, 0, 1))
        self.engine.set_tensor(
            self.input["index"], convert(rgb[None], self.input, True)
        )
        self.engine.invoke()
        return convert(self.engine.get_tensor(self.output["index"]), self.output, False)


class Detector:
    def __init__(self, task, path, size, threads, conf=0.25, iou=0.7):
        self.task, self.size, self.conf, self.iou = task, size, conf, iou
        path = Path(path)
        self.backend = (Lite if path.suffix == ".tflite" else Ncnn)(path, size, threads)
        self.hashes = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.backend.files
        }

    def __call__(self, frame, origin=(0, 0)):
        start = monotonic_ns()
        rgb, transform = letterbox(frame, self.size)
        ready = monotonic_ns()
        raw = self.backend(rgb)
        done = monotonic_ns()
        boxes = decode(
            raw,
            self.task,
            self.size,
            transform,
            frame.shape,
            origin,
            self.conf,
            self.iou,
            self.backend.normalized,
        )
        return {
            "boxes": boxes,
            "pre_ms": (ready - start) / 1e6,
            "infer_ms": (done - ready) / 1e6,
            "decode_ms": (monotonic_ns() - done) / 1e6,
        }
