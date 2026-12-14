"""Portable identities and receipts. Importing this package needs no ML runtime."""

import hashlib
import json
import math
import re
from pathlib import Path


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(value):
    data = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def require_hash(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
        raise ValueError("Expected SHA-256")


def snapshot(task, classes, samples):
    if (
        task not in ("detect", "obb")
        or not isinstance(classes, (list, tuple))
        or not classes
        or any(not isinstance(c, str) or not c.strip() for c in classes)
        or len(set(classes)) != len(classes)
    ):
        raise ValueError("Invalid task or class map")
    samples = list(samples)
    groups = {}
    ids = set()
    for sample in samples:
        key, split = sample["id"], sample["split"]
        if not key or key in ids or split not in ("train", "val", "test", "review"):
            raise ValueError("Duplicate ID or invalid split")
        ids.add(key)
        require_hash(sample["sha256"])
        if sample.get("labels_sha256") is not None:
            require_hash(sample["labels_sha256"])
        for field in ("sha256", "group"):
            value = sample[field]
            if not value or groups.setdefault((field, value), split) != split:
                raise ValueError(f"Missing or overlapping {field} for {key}")
    if not ids:
        raise ValueError("Empty dataset")
    data = {
        "schema_version": 1,
        "task": task,
        "classes": list(classes),
        "samples": sorted(samples, key=lambda s: s["id"]),
    }
    return dict(dataset_sha256=identity(data), **data)


def receipt(dataset, checkpoint, settings, rows):
    """Rows are per-image, including explicit empty predictions. Coordinates are normalized."""
    require_hash(checkpoint)
    expected = snapshot(dataset["task"], dataset["classes"], dataset["samples"])
    if expected != dataset:
        raise ValueError("Dataset identity mismatch")
    remaining = {s["id"] for s in dataset["samples"]}
    width = 4 if dataset["task"] == "detect" else 8
    rows = list(rows)
    for row in rows:
        if row["id"] not in remaining:
            raise ValueError("Duplicate or unexpected prediction")
        remaining.remove(row["id"])
        for det in row["detections"]:
            box = det["box"]
            cls = det["class"]
            if type(cls) is not int or not 0 <= cls < len(dataset["classes"]):
                raise ValueError("Unknown class")
            if (
                len(box) != width
                or not all(math.isfinite(x) for x in box)
                or not 0 <= det["score"] <= 1
            ):
                raise ValueError("Invalid geometry or score")
            if width == 4:
                if not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
                    raise ValueError("Invalid normalized XYXY")
            else:
                # Predicted corners may extend outside the frame. Never clamp an OBB.
                pts = list(zip(box[::2], box[1::2]))
                turns = []
                for i, (x, y) in enumerate(pts):
                    a, b = pts[i - 1]
                    c, d = pts[(i + 1) % 4]
                    turns.append((x - a) * (d - y) - (y - b) * (c - x))
                if not (min(turns) > 0 or max(turns) < 0):
                    raise ValueError("Expected an ordered convex quadrilateral")
    if remaining:
        raise ValueError(f"Missing prediction coverage for {len(remaining)} images")
    record = {
        "schema_version": 1,
        "dataset_sha256": dataset["dataset_sha256"],
        "checkpoint_sha256": checkpoint,
        "settings": settings,
        "predictions": sorted(rows, key=lambda s: s["id"]),
    }
    return dict(run_sha256=identity(record), **record)


def replay(dataset, run, threshold=0.25):
    checked = receipt(
        dataset, run["checkpoint_sha256"], run["settings"], run["predictions"]
    )
    if checked != run or not 0 <= threshold <= 1:
        raise ValueError("Receipt or threshold mismatch")
    counts = [
        sum(d["score"] >= threshold for d in r["detections"])
        for r in run["predictions"]
    ]
    return {
        "run_sha256": run["run_sha256"],
        "images": len(counts),
        "empty": counts.count(0),
        "detections": sum(counts),
        "threshold": threshold,
    }


def compare(dataset, left, right, threshold=0.25):
    return [replay(dataset, r, threshold) for r in (left, right)]
