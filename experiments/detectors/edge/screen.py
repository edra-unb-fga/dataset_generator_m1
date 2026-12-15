"""Run from staged directory with detector.py on PYTHONPATH."""

import json
import zipfile
from pathlib import Path

import cv2
from vision_runs.train import verify


def predict(model, image, size, origin=(0, 0)):
    result = model.predict(
        image, imgsz=size, device=0, verbose=False, rect=False, conf=0.1, iou=0.7
    )[0]
    if result.obb is None:
        return [
            {
                "xyxy": box,
                "score": score,
                "class_id": int(cls),
                "class_name": result.names[int(cls)],
            }
            for box, score, cls in zip(
                result.boxes.xyxy.tolist(),
                result.boxes.conf.tolist(),
                result.boxes.cls.tolist(),
                strict=True,
            )
        ]
    return [
        {"corners": (box.cpu().numpy() + origin).tolist(), "score": score}
        for box, score, cls in zip(result.obb.xyxyxyxy, result.obb.conf.tolist())
    ]


def prepare_inputs():
    """Validate the entire screen before any conversion or inference."""
    inputs = {}
    for name in ("pad", "bag", "field"):
        if not Path(name).exists():
            with zipfile.ZipFile(name + ".zip") as archive:
                archive.extractall()
        if name != "field":
            _, splits = verify(Path(name))
            inputs[name] = [Path(f).relative_to(Path.cwd()) for f in splits["val"]]
    fields = json.loads(Path("field.json").read_text())
    frames = sorted(Path("field").glob("*.jpg"))
    if not frames or {p.name for p in frames} != set(fields):
        raise ValueError("Incomplete field frame coverage")
    inputs["bag"].extend(frames)
    Path("results").mkdir(exist_ok=True)
    return inputs


def run(pad, bag, tag):
    inputs = prepare_inputs()
    for task, model in [("pad", pad), ("bag", bag)]:
        rows = {}
        paths = inputs[task]
        for path in paths:
            im = cv2.imread(str(path))
            row = {"shape": im.shape[:2], "full": model(im)}
            if task == "bag":
                pads = [p for p in pad(im) if p["score"] > 0.25]
                row["pads"] = pads
                if len(pads) == 1:
                    from detector import square_crop

                    for margin in [0.1, 0.2, 0.35]:
                        roi, info = square_crop(im, pads[0]["xyxy"], margin)
                        row[str(margin)] = dict(info, boxes=bag(roi, info["origin"]))
            rows[str(path)] = row
        Path(f"results/{tag}-{task}.json").write_text(json.dumps(rows))
        print(tag, task, len(rows), flush=True)


if __name__ == "__main__":
    from ultralytics import YOLO

    prepare_inputs()
    p, b = YOLO("pad.pt"), YOLO("bag.pt")
    if p.names != dict(enumerate(verify(Path("pad"))[0]["classes"])):
        raise ValueError("Pad checkpoint class map mismatch")
    for size in [192, 320, 256, 224, 160, 288, 384]:
        run(
            lambda im, size=size: predict(p, im, min(size, 320)),
            lambda im, o=(0, 0), size=size: predict(b, im, size, o),
            f"pt{size}",
        )
