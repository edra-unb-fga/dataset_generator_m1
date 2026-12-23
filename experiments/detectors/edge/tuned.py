"""Compare the fine-tune using the same square inference and raw deployment decoder."""

import json
import shutil
from pathlib import Path

from convert import save_record
from detector import Detector
from screen import predict, prepare_inputs, run
from ultralytics import YOLO
from vision_runs import digest
from vision_runs.train import verify

if __name__ == "__main__":
    prepare_inputs()
    weights = Path("tune/fit/weights/best.pt")
    status = json.loads(Path("tune/status.json").read_text())
    if status["status"] != "complete" or digest(weights) != status["best_sha256"]:
        raise ValueError("Expected the verified best checkpoint of a completed run")
    dataset, _ = verify(Path("pad"))
    if dataset["dataset_sha256"] != status["recipe"]["dataset"]:
        raise ValueError("Fine-tune dataset mismatch")
    pad, bag = YOLO(weights), YOLO("bag.pt")
    if pad.names != dict(enumerate(dataset["classes"])):
        raise ValueError("Fine-tune class map mismatch")
    run(
        lambda im: predict(pad, im, 192),
        lambda im, o=(0, 0): predict(bag, im, 192, o),
        "tuned192",
    )
    opts = {"format": "ncnn", "quantize": 32, "device": "cpu", "imgsz": 192, "batch": 1}
    out = Path(YOLO(weights).export(**opts))
    dest = Path("models/tuned192/pad")
    dest.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        if f.suffix in (".bin", ".param", ".yaml"):
            shutil.copy(f, dest)
    p, b = (
        Detector("pad", dest, 192, 2, 0.1),
        Detector("bag", "models/ncnn32_192/bag", 192, 2, 0.1),
    )
    save_record(dest, p, opts, dataset, weights)
    run(
        lambda im: p(im)["boxes"],
        lambda im, o=(0, 0): b(im, o)["boxes"],
        "tuned_ncnn192",
    )
