"""Class-aware greedy matching in original pixels, separate center-only field probe."""

import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np


def poly(box):
    x, y, r, b = box
    return np.float32([[x, y], [r, y], [r, b], [x, b]])


def truth(line, shape):
    cls, *box = map(float, line.split())
    if cls not in (0, 1) or (len(box) != 4 and cls != 0):
        raise ValueError("Unexpected class")
    if len(box) == 4:
        x, y, w, h = box
        corners = poly([x - w / 2, y - h / 2, x + w / 2, y + h / 2])
    else:
        corners = np.float32(box).reshape(4, 2)
    return corners * np.float32(shape[::-1])


def overlap(a, b):
    area = cv2.intersectConvexConvex(a, b)[0]
    return area / (cv2.contourArea(a) + cv2.contourArea(b) - area)


def angle(a):
    edges = np.roll(a, 1, axis=0) - a
    x, y = edges[np.linalg.norm(edges, axis=1).argmax()]
    return float(np.degrees(np.arctan2(y, x)))


def evaluate(data, z, field, key, threshold=0.25):
    stats = {
        "objects": 0,
        "tp": 0,
        "fp": 0,
        "covered": 0,
        "center_hits": 0,
        "alarms": 0,
        "small": 0,
        "small_hits": 0,
    }
    names = ["pad"]
    two_classes = False
    if "pad/snapshot.json" in z.namelist():
        from pad_designs import CLASSES

        names = json.loads(z.read("pad/snapshot.json"))["classes"]
        if names not in (["pad"], CLASSES):
            raise ValueError("Unknown pad class order")
        two_classes = names == CLASSES
    matched = []
    losses = []
    for name, row in data.items():
        h, w = row["shape"]
        crop = row.get(key, {}) if key != "full" else {}
        dets = row[key] if key == "full" else crop.get("boxes", [])
        selected = [
            d
            for d in sorted(dets, key=lambda d: -d["score"])
            if d["score"] >= threshold
        ]
        predictions = [
            poly(d["xyxy"]) if "xyxy" in d else np.float32(d["corners"])
            for d in selected
        ]
        if name.startswith("field/"):
            point = field[Path(name).name]
            if point is None:
                stats["alarms"] += int(bool(predictions))
            elif any(
                np.linalg.norm(p.mean(axis=0) - np.array(point) * [w, h]) <= 0.05 * w
                for p in predictions
            ):
                stats["center_hits"] += 1
            continue
        labels = z.read(name.replace("/images/", "/labels/")[:-3] + "txt").decode()
        targets = [truth(line, (h, w)) for line in labels.splitlines() if line.strip()]
        categories = [
            int(line.split()[0]) for line in labels.splitlines() if line.strip()
        ]
        if any(c not in range(2 if two_classes else 1) for c in categories):
            raise ValueError("Label conflicts with snapshot")
        if two_classes and any(
            type(d.get("class_id")) is not int
            or d["class_id"] not in (0, 1)
            or d.get("class_name") != names[d["class_id"]]
            for d in selected
        ):
            raise ValueError("Missing or inconsistent pad design")
        if not two_classes and any(
            d.get("class_id") not in (None, 0) for d in selected
        ):
            raise ValueError("Multiclass prediction on single-class labels")
        stats["objects"] += len(targets)

        def small(t, w=w):
            return int(np.ptp(t[:, 0]) < 0.15 * w)

        stats["small"] += sum(map(small, targets))
        for t in targets:
            if (
                crop
                and np.all(t >= crop["origin"])
                and np.all(t <= np.array(crop["origin"]) + crop["side"])
            ):
                stats["covered"] += 1
        for p, det in zip(predictions, selected, strict=True):
            iou, i = max(
                (
                    (overlap(p, t), i)
                    for i, t in enumerate(targets)
                    if not two_classes or categories[i] == det["class_id"]
                ),
                default=(0, None),
            )
            if iou < 0.5:
                stats["fp"] += 1
                continue
            categories.pop(i)
            t = targets.pop(i)
            stats["tp"] += 1
            stats["small_hits"] += small(t)
            matched.append(
                [
                    iou,
                    float(
                        np.linalg.norm(p.mean(axis=0) - t.mean(axis=0))
                        / np.ptp(t[:, 0])
                    ),
                    abs((angle(t) - angle(p) + 90) % 180 - 90),
                ]
            )
        if targets:
            losses.append(name)
    if matched:
        stats["median"], stats["p95"] = (
            np.percentile(matched, [50, 95], axis=0).round(4).tolist()
        )
    if all(n.startswith("pad/") for n in data) and matched:
        stats["median"][2] = stats["p95"][2] = None
    return dict(stats, losses=losses)


def main(root):
    report = {}
    with zipfile.ZipFile(root / "field.zip") as z:
        field = json.loads(z.read("field.json"))
    for task in ("pad", "bag"):
        with zipfile.ZipFile(root / (task + ".zip")) as z:
            ids = {f for f in z.namelist() if "/images/val/" in f}
            if task == "bag":
                ids.update("field/" + n for n in field)
            for path in sorted((root / "results").glob("*-" + task + ".json")):
                data = json.loads(path.read_text())
                if set(data) != ids:
                    raise ValueError("Incomplete coverage")
                results = report[path.stem] = {}
                for key in (
                    ["full"] if task == "pad" else ["full", "0.1", "0.2", "0.35"]
                ):
                    results[key] = evaluate(data, z, field, key)
                s = results["full"]
                print(
                    path.stem,
                    s["tp"],
                    s["objects"],
                    s["fp"],
                    s.get("median"),
                    s["small_hits"],
                    s["small"],
                    [
                        (t["covered"], t["tp"], t["center_hits"], t["alarms"])
                        for t in results.values()
                    ]
                    if task == "bag"
                    else "",
                )
    (root / "scores.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
