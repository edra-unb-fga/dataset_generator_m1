"""Run from staged directory with detector.py on PYTHONPATH."""

import json
import zipfile
from pathlib import Path

import cv2
from detector import square_crop
from ultralytics import YOLO


def predict(model, image, size, origin=(0, 0)):
    result = model.predict(
        image, imgsz=size, device=0, verbose=False, rect=False, conf=0.1, iou=0.7
    )[0]
    if result.obb is None:
        return [
            {"xyxy": box, "score": score}
            for box, score in zip(
                result.boxes.xyxy.tolist(), result.boxes.conf.tolist()
            )
        ]
    return [
        {"corners": (box.cpu().numpy() + origin).tolist(), "score": score}
        for box, score in zip(result.obb.xyxyxyxy, result.obb.conf.tolist())
    ]


def run(pad, bag, tag):
    for task, model in [("pad", pad), ("bag", bag)]:
        rows = {}
        paths = sorted(Path(task + "/images/val").glob("*.jpg"))
        if task == "bag":
            paths += sorted(Path("field").glob("*.jpg"))
        for path in paths:
            im = cv2.imread(str(path))
            row = {"shape": im.shape[:2], "full": model(im)}
            if task == "bag":
                pads = [p for p in pad(im) if p["score"] > 0.25]
                row["pads"] = pads
                if len(pads) == 1:
                    for margin in [0.1, 0.2, 0.35]:
                        roi, info = square_crop(im, pads[0]["xyxy"], margin)
                        row[str(margin)] = dict(info, boxes=bag(roi, info["origin"]))
            rows[str(path)] = row
        Path(f"results/{tag}-{task}.json").write_text(json.dumps(rows))
        print(tag, task, len(rows), flush=True)


if __name__ == "__main__":
    Path("results").mkdir(exist_ok=True)
    for name in ("pad", "bag", "field"):
        with zipfile.ZipFile(name + ".zip") as z:
            z.extractall()
    p, b = YOLO("pad.pt"), YOLO("bag.pt")
    for size in [192, 320, 256, 224, 160, 288, 384]:
        run(
            lambda im, size=size: predict(p, im, min(size, 320)),
            lambda im, o=(0, 0), size=size: predict(b, im, size, o),
            f"pt{size}",
        )
