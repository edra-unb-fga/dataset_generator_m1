"""Ultralytics raw detection and OBB heads, with no training dependencies."""

import hashlib
import math
from pathlib import Path
from time import monotonic_ns

import cv2
import numpy as np

PAD_CLASSES = ("landing_base", "takeoff_base")
LEGACY_PAD_CLASS = "pad"
TASK_CHANNELS = {"pad": (5, 6), "bag": (6,)}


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


def _prepare_raw(raw, task, size):
    if task not in TASK_CHANNELS:
        raise ValueError(f"Unsupported task: {task}")
    if size <= 0 or size % 32:
        raise ValueError(f"Expected positive stride-32 size, got {size}")
    allowed = TASK_CHANNELS[task]
    anchors = sum((size // stride) ** 2 for stride in (8, 16, 32))
    raw = np.asarray(raw)
    if raw.ndim == 3 and raw.shape[0] == 1:
        raw = raw[0]
    if raw.ndim == 2 and raw.shape[1] == anchors and raw.shape[0] in allowed:
        raw = raw.T
    if raw.ndim != 2 or raw.shape[0] != anchors or raw.shape[1] not in allowed:
        expected = allowed[0] if len(allowed) == 1 else " or ".join(map(str, allowed))
        raise ValueError(
            f"Expected {anchors} anchors with {expected} raw channels, got {raw.shape}"
        )
    if not np.isfinite(raw).all():
        raise ValueError("Non-finite output")
    return raw


def _transform_boxes(boxes, size, transform, origin, normalized):
    gain, left, top = transform
    if normalized:
        boxes *= size
    boxes[:, :2] -= (left, top)
    boxes /= gain
    boxes[:, :2] += origin
    return boxes


def _nms_pad(boxes, scores, class_ids, conf, iou, two_class):
    if not two_class:
        return np.asarray(
            cv2.dnn.NMSBoxes(boxes.tolist(), scores.tolist(), conf, iou),
            dtype=int,
        ).ravel()[:300]
    kept = []
    for cls_id in range(len(PAD_CLASSES)):
        idx = np.flatnonzero(class_ids == cls_id)
        if not len(idx):
            continue
        sub = cv2.dnn.NMSBoxes(boxes[idx].tolist(), scores[idx].tolist(), conf, iou)
        kept_idx = np.asarray(sub, dtype=int).ravel()
        if len(kept_idx):
            kept.append(idx[kept_idx])
    if not kept:
        return np.empty(0, dtype=int)
    keep = np.concatenate(kept)
    return keep[np.argsort(-scores[keep], kind="stable")][:300]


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
    raw = _prepare_raw(raw, task, size)
    if task == "pad":
        two_class = raw.shape[1] == 4 + len(PAD_CLASSES)
        if two_class:
            class_scores = raw[:, 4:]
            class_ids = np.argmax(class_scores, axis=1)
            scores = class_scores[np.arange(len(raw)), class_ids]
        else:
            class_ids = None
            scores = raw[:, 4]
        mask = (scores > conf) & (raw[:, 2] > 0) & (raw[:, 3] > 0)
        boxes = raw[mask, :4].astype(np.float32)
        if not len(boxes):
            return []
        scores = scores[mask].astype(np.float32)
        if two_class:
            class_ids = class_ids[mask]
        _transform_boxes(boxes, size, transform, origin, normalized)
        boxes[:, :2] -= boxes[:, 2:4] / 2
        keep = _nms_pad(boxes, scores, class_ids, conf, iou, two_class)
        result = []
        h, w = shape[:2]
        for i in keep.tolist():
            x, y, bw, bh = boxes[i].tolist()
            box = [max(0, x), max(0, y), min(w, x + bw), min(h, y + bh)]
            if box[2] > box[0] and box[3] > box[1]:
                cls_id = int(class_ids[i]) if two_class else None
                cls_name = PAD_CLASSES[cls_id] if two_class else LEGACY_PAD_CLASS
                result.append(
                    {
                        "xyxy": box,
                        "score": float(scores[i]),
                        "class_id": cls_id,
                        "class_name": cls_name,
                    }
                )
        return result
    rows = raw[(raw[:, 4] > conf) & (raw[:, 2] > 0) & (raw[:, 3] > 0)].astype(
        np.float32
    )
    rows[:, :4] = _transform_boxes(rows[:, :4], size, transform, origin, normalized)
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
        if task not in TASK_CHANNELS:
            raise ValueError(f"Unsupported task: {task}")
        if size <= 0 or size % 32:
            raise ValueError(f"Expected positive stride-32 size, got {size}")
        self.task, self.size, self.conf, self.iou = task, size, conf, iou
        self.classes = None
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
        if self.task == "pad":
            channels = min(np.asarray(raw).shape[-2:])
            self.classes = (
                PAD_CLASSES if channels == 4 + len(PAD_CLASSES) else (LEGACY_PAD_CLASS,)
            )
        else:
            self.classes = ("bag",)
        return {
            "boxes": boxes,
            "pre_ms": (ready - start) / 1e6,
            "infer_ms": (done - ready) / 1e6,
            "decode_ms": (monotonic_ns() - done) / 1e6,
        }
