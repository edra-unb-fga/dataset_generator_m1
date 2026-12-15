"""Standalone CPU benchmark. See README.md for the JSONL contract."""

import os

for key in (
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "OMP_NUM_THREADS",
    "OPENCV_FFMPEG_THREADS",
):
    os.environ[key] = "1"

import argparse
import json
import math
import platform
import resource
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic_ns, process_time

import cv2
import numpy as np
from detector import LEGACY_PAD_CLASS, PAD_CLASSES, Detector, square_crop


class Latest:
    """A single reader owns the capture. EOF leaves the last pending frame intact."""

    def __init__(self, cap, camera, fps):
        self.cap, self.camera, self.fps = cap, camera, fps
        self.slot = self.error = None
        self.done = False
        self.drops = self.count = 0
        self.condition = threading.Condition()
        self.stop = threading.Event()
        self.reader = threading.Thread(target=self.read, daemon=True)

    def read(self):
        try:
            base = monotonic_ns()
            while not self.stop.is_set():
                start = monotonic_ns()
                ok, frame = self.cap.read()
                end = monotonic_ns()
                if not ok:
                    if self.camera:
                        raise RuntimeError("Camera read failed")
                    break
                if not self.camera:
                    due = base + round(self.count * 1e9 / self.fps)
                    if self.stop.wait(max(0, (due - end) / 1e9)):
                        break
                with self.condition:
                    if self.stop.is_set():
                        break
                    self.drops += int(self.slot is not None)
                    self.count += 1
                    self.slot = (
                        self.count,
                        monotonic_ns(),
                        frame,
                        self.drops,
                        (end - start) / 1e6,
                    )
                    self.condition.notify()
        except Exception as exc:  # noqa: BLE001 - propagate reader failures to the main thread
            self.error = exc
        finally:
            self.cap.release()
            with self.condition:
                self.done = True
                self.condition.notify()

    def take(self):
        with self.condition:
            self.condition.wait_for(lambda: self.slot is not None or self.done)
            if self.error:
                raise self.error
            item, self.slot = self.slot, None
            return item


def track(previous, gray, box):
    """Robust translation from sparse optical flow inside the previous pad."""
    x, y, r, b = map(round, box)
    if r <= x or b <= y or previous.shape != gray.shape:
        return None
    points = cv2.goodFeaturesToTrack(previous[y:b, x:r], 50, 0.01, 5)
    if points is None or len(points) < 4:
        return None
    points += (x, y)
    moved, status, error = cv2.calcOpticalFlowPyrLK(previous, gray, points, None)
    offsets = (moved - points)[(status == 1) & (error < 20)]
    if len(offsets) < 4:
        return None
    dx, dy = np.median(offsets, axis=0).tolist()
    inliers = np.linalg.norm(offsets - (dx, dy), axis=1) < 3
    if inliers.sum() < max(4, len(points) * 0.5):
        return None
    h, w = gray.shape
    if x + dx < 0 or y + dy < 0 or r + dx > w or b + dy > h:
        return None
    return [x + dx, y + dy, r + dx, b + dy]


def _check_pad_class(pad_class, model, boxes=()):
    if pad_class == "any":
        return
    if getattr(model, "classes", None) == (LEGACY_PAD_CLASS,) or any(
        box.get("class_id") is None and box.get("class_name") == LEGACY_PAD_CLASS
        for box in boxes
    ):
        raise ValueError(
            f"Legacy 5-channel pad model cannot filter by --pad-class {pad_class}"
        )


class Pipeline:
    def __init__(self, args, models, pool=None):
        self.args, self.models, self.pool = args, models, pool
        self.state = None

    def __call__(self, frame, idx, stamp):
        a = self.args
        out = {
            "pad": None,
            "bag": None,
            "track_ms": 0.0,
            "crop_ms": 0.0,
            "pad_age_ms": None,
            "pad_status": "unused",
            "crop": None,
            "pad_box": None,
            "pad_class_id": None,
            "pad_class_name": None,
        }
        if a.mode == "parallel":
            jobs = {
                key: self.pool.submit(model, frame)
                for key, model in self.models.items()
            }
            out.update({key: job.result() for key, job in jobs.items()})
        elif "pad" in self.models:
            start = monotonic_ns()
            gray = (
                cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if a.mode == "tracked" else None
            )
            if self.state:
                last_id, last_stamp, old, box, cls_id, cls_name = self.state
                age = (stamp - last_stamp) / 1e6
                if idx - last_id < a.every and age < a.max_age_ms:
                    shifted = track(old, gray, box)
                    self.state = (
                        (last_id, last_stamp, gray, shifted, cls_id, cls_name)
                        if shifted
                        else None
                    )
                    out.update(
                        pad_status="tracked" if shifted else "lost",
                        pad_box=shifted,
                        pad_class_id=cls_id if shifted else None,
                        pad_class_name=cls_name if shifted else None,
                        pad_age_ms=age,
                    )
            out["track_ms"] = (monotonic_ns() - start) / 1e6
            if out["pad_status"] == "unused":
                out["pad"] = self.models["pad"](frame)
        if out["pad"] is not None:
            boxes = out["pad"]["boxes"]
            pad_class = getattr(a, "pad_class", "any")
            _check_pad_class(pad_class, self.models["pad"], boxes)
            candidates = (
                boxes
                if pad_class == "any"
                else [b for b in boxes if b.get("class_name") == pad_class]
            )
            selected = candidates[0] if len(candidates) == 1 else None
            box = selected["xyxy"] if selected else None
            cls_id = selected.get("class_id") if selected else None
            cls_name = selected.get("class_name") if selected else None
            out.update(
                pad_status="fresh" if box else "ambiguous" if candidates else "missing",
                pad_box=box,
                pad_class_id=cls_id,
                pad_class_name=cls_name,
                pad_age_ms=0 if box else None,
            )
            if a.mode == "tracked":
                self.state = (idx, stamp, gray, box, cls_id, cls_name) if box else None
        if a.mode in ("fresh", "tracked"):
            if out["pad_box"]:
                start = monotonic_ns()
                crop, info = square_crop(frame, out["pad_box"], a.margin)
                out.update(crop=info, crop_ms=(monotonic_ns() - start) / 1e6)
                out["bag"] = self.models["bag"](crop, info["origin"])
        elif a.mode in ("bag", "serial"):
            out["bag"] = self.models["bag"](frame)
        out["dual_inference"] = out["pad"] is not None and out["bag"] is not None
        out["fresh_pair"] = out["pad_status"] == "fresh" and bool(
            out["bag"] and out["bag"]["boxes"]
        )
        return out


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--mode",
        choices=["pad", "bag", "serial", "parallel", "fresh", "tracked"],
        required=True,
    )
    p.add_argument("--source", default="0", help="camera index or video path")
    p.add_argument("--fps", type=float, help="replay rate or requested camera rate")
    p.add_argument("--output", required=True)
    p.add_argument("--frames", type=int, default=0, help="0 runs until EOF or Ctrl-C")
    p.add_argument("--warmup", type=int, default=5)
    p.add_argument("--budget", type=int, default=4)
    for key in ("pad", "bag"):
        p.add_argument("--" + key)
        p.add_argument("--" + key + "-size", type=int, default=192)
        p.add_argument("--" + key + "-threads", type=int)
        p.add_argument("--" + key + "-conf", type=float)
    p.add_argument(
        "--pad-class",
        choices=["any", *PAD_CLASSES],
        default="any",
        help="target pad class for fresh/tracked crop selection and fresh_pair",
    )
    p.add_argument("--conf", type=float, default=0.25)
    p.add_argument("--iou", type=float, default=0.7)
    p.add_argument("--margin", type=float, default=0.2)
    p.add_argument("--every", type=int, default=2)
    p.add_argument("--max-age-ms", type=float, default=200)
    a = p.parse_args(argv)
    if not (
        0 <= a.margin <= 1
        and 0 <= a.iou <= 1
        and 0 <= a.conf <= 1
        and a.every >= 1
        and 0 < a.max_age_ms < math.inf
        and a.frames >= 0
        and a.warmup >= 0
        and (a.fps is None or 0 < a.fps < math.inf)
    ):
        p.error("invalid threshold, cadence or count")
    a.tasks = [a.mode] if a.mode in ("pad", "bag") else ["pad", "bag"]
    threads = []
    for key in a.tasks:
        value = getattr(a, key + "_conf")
        if value is not None and not 0 <= value <= 1:
            p.error("invalid confidence")
        setattr(a, key + "_conf", a.conf if value is None else value)
        size = getattr(a, key + "_size")
        if not getattr(a, key) or size <= 0 or size % 32:
            p.error(f"--{key} required with positive stride-32 size")
        field = key + "_threads"
        if getattr(a, field) is None:
            setattr(a, field, a.budget // 2 if a.mode == "parallel" else a.budget)
        threads.append(getattr(a, field))
    if (
        min(threads) < 1
        or (sum(threads) if a.mode == "parallel" else max(threads)) > a.budget
    ):
        p.error("invalid inference thread budget")
    return a


def runtime_info():
    info = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
    }
    for name in ("ncnn", "ai-edge-litert", "tflite-runtime"):
        try:
            info[name] = version(name)
        except PackageNotFoundError:
            pass
    return info


def measure(a, models, pool, file):
    for _ in range(a.warmup):
        for model in models.values():
            model(np.zeros((360, 640, 3), np.uint8))
    if "pad" in models:
        _check_pad_class(getattr(a, "pad_class", "any"), models["pad"])
    pipeline = Pipeline(a, models, pool)
    camera = a.source.isdecimal()
    cap = cv2.VideoCapture(int(a.source) if camera else a.source)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {a.source}")
    if camera:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if a.fps:
            cap.set(cv2.CAP_PROP_FPS, a.fps)
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not camera:
        fps = a.fps or fps
        if not 0 < fps < math.inf:
            cap.release()
            raise ValueError("Set --fps for a video without a valid frame rate")
    source = Latest(cap, camera, fps)
    print(
        json.dumps(
            {
                "type": "run",
                "args": vars(a),
                "runtime": runtime_info(),
                "sha256": {key: model.hashes for key, model in models.items()},
                "fps": fps if math.isfinite(fps) else None,
            }
        ),
        file=file,
        flush=True,
    )
    dual_calls = 0
    pad_class_counts = {}
    latencies, intervals, pair_times = [], [], []
    last = None
    cpu_start = process_time()
    start = monotonic_ns()
    source.reader.start()
    try:
        while not a.frames or len(latencies) < a.frames:
            item = source.take()
            if item is None:
                break
            idx, stamp, frame, drops, read_ms = item
            age = (monotonic_ns() - stamp) / 1e6
            row = pipeline(frame, idx, stamp)
            if row["pad"] is not None:
                for box in row["pad"]["boxes"]:
                    name = box.get("class_name")
                    if name is not None:
                        pad_class_counts[name] = pad_class_counts.get(name, 0) + 1
            ready = monotonic_ns()
            row.update(
                type="frame",
                id=idx,
                capture_ns=stamp,
                shape=frame.shape[:2],
                drops=drops,
                read_ms=read_ms,
                age_ms=age,
                result_ms=(ready - stamp) / 1e6,
            )
            payload = json.dumps(row, allow_nan=False)
            # Timestamp handoff to the local JSONL sink, including payload serialization.
            now = monotonic_ns()
            latency = (now - stamp) / 1e6
            interval = (now - last) / 1e6 if last is not None else None
            timing = {
                "publish_ms": (now - ready) / 1e6,
                "latency_ms": latency,
                "interval_ms": interval,
                "late": latency > 50,
            }
            print(payload[:-1] + "," + json.dumps(timing)[1:], file=file, flush=True)
            last = now
            latencies.append(latency)
            if interval is not None:
                intervals.append(interval)
            dual_calls += int(row["dual_inference"])
            if row["fresh_pair"]:
                pair_times.append(now)
    except KeyboardInterrupt:
        pass
    finally:
        end = monotonic_ns()
        cpu = process_time() - cpu_start
        source.stop.set()
        source.reader.join(timeout=2)
    if not latencies:
        raise RuntimeError("No frames delivered")
    elapsed = (end - start) / 1e9
    gaps = np.diff([start, *pair_times, end]) / 1e6
    summary = {
        "type": "summary",
        "seconds": elapsed,
        "frames": len(latencies),
        "captured": source.count,
        "drops": source.drops,
        "pending": int(source.slot is not None),
        "fps": len(latencies) / elapsed,
        "dual_inference_frames": dual_calls,
        "dual_inference_hz": dual_calls / elapsed,
        "fresh_pairs": len(pair_times),
        "fresh_pairs_s": len(pair_times) / elapsed,
        "pad_class_counts": dict(sorted(pad_class_counts.items())),
        "max_pair_gap_ms": float(max(gaps)),
        "max_interval_ms": max(intervals, default=None),
        "late": sum(x > 50 for x in latencies),
        "cpu_percent": 100 * cpu / elapsed,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "latency_ms": dict(
            zip(("p50", "p95", "p99"), np.percentile(latencies, [50, 95, 99]).tolist())
        ),
    }
    print(json.dumps(summary), file=file, flush=True)
    return summary


def main():
    a = parse()
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    models = {
        k: Detector(
            k,
            getattr(a, k),
            getattr(a, k + "_size"),
            getattr(a, k + "_threads"),
            getattr(a, k + "_conf"),
            a.iou,
        )
        for k in a.tasks
    }
    with (
        Path(a.output).open("x") as file,
        ThreadPoolExecutor(2) if a.mode == "parallel" else nullcontext() as pool,
    ):
        print(json.dumps(measure(a, models, pool, file), indent=2))


if __name__ == "__main__":
    main()
