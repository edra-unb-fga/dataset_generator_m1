"""Export batch-one models and run deployment decoder on development data."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import torch
from detector import Detector
from screen import prepare_inputs, run
from ultralytics import YOLO
from vision_runs import identity
from vision_runs.train import verify


def export(size, fmt, bits):
    if (fmt, bits) not in {("litert", 8), ("ncnn", 16), ("ncnn", 32)}:
        raise ValueError("Unsupported format and precision")
    prepare_inputs()
    tag = f"{fmt}{bits}_{size}"
    paths = []
    for task in ("pad", "bag"):
        dataset, splits = verify(Path(task))
        target = Path("models") / tag / task
        target.mkdir(parents=True, exist_ok=True)
        opts = {
            "format": fmt,
            "quantize": bits,
            "device": "cpu",
            "imgsz": size,
            "batch": 1,
        }
        if bits == 8:
            root = Path(task).resolve()
            calibration = root / "cal.txt"
            calibration.write_text("\n".join(splits["train"]) + "\n")
            yaml = root / "cal.yaml"
            yaml.write_text(
                f"path: {root}\ntrain: cal.txt\nval: cal.txt\nnames: [{task}]\n"
            )
            opts.update(data=str(yaml))
        out = Path(YOLO(task + ".pt").export(**opts))
        if out.is_dir():
            for f in out.iterdir():
                if f.suffix in [".bin", ".param", ".yaml"]:
                    shutil.copy(f, target)
            paths.append(target)
        else:
            paths.append(Path(shutil.copy(out, target)))
        model = Detector(task, paths[-1], size, 2, 0.1)
        record = {
            "settings": opts,
            "dataset_sha256": dataset["dataset_sha256"],
            "hashes": model.hashes,
            "checkpoint": hashlib.sha256(Path(task + ".pt").read_bytes()).hexdigest(),
        }
        if bits == 8:
            record["calibration"] = identity(
                [s for s in dataset["samples"] if s["split"] == "train"]
            )
            ts = model.backend.engine.get_tensor_details()
            record["int8_tensors"] = sum(t["dtype"].__name__ == "int8" for t in ts)
            if not record["int8_tensors"]:
                raise ValueError("No INT8 tensors")
        (target / "record.json").write_text(json.dumps(record))
    p, b = [Detector(t, path, size, 2, 0.1) for t, path in zip(("pad", "bag"), paths)]
    run(lambda im: p(im)["boxes"], lambda im, o=(0, 0): b(im, o)["boxes"], tag)


if __name__ == "__main__":
    torch.set_num_threads(2)
    for item in sys.argv[1:]:
        fmt, bits, size = item.split("-")
        export(int(size), fmt, int(bits))
