"""Export batch-one models and run deployment decoder on development data."""

import json
import shutil
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np
from screen import prepare_inputs, run
from vision_runs import digest, identity
from vision_runs.train import verify


def runtime_evidence(model):
    """Check the actual runtime and raw head, separately from export options."""
    from detector import decode

    backend, size = model.backend, model.size
    info = {
        "parity": "unmeasured",
        "head": "raw",
        "preprocessing": "square letterbox RGB / 255",
        "nms": {
            "confidence": model.conf,
            "iou": model.iou,
            "method": "rotated IoU" if model.task == "bag" else "OpenCV NMSBoxes",
        },
    }
    if backend.normalized:
        info.update(
            input_layout="NCHW" if backend.chw else "NHWC",
            coordinates="normalized xywh",
            input_dtype=backend.input["dtype"].__name__,
            output_dtype=backend.output["dtype"].__name__,
        )
    else:
        opt = backend.net.opt
        if opt.use_fp16_packed or opt.use_fp16_storage or opt.use_fp16_arithmetic:
            raise ValueError("Unexpected NCNN FP16 options")
        with backend.files[1].open("rb") as stream:
            if stream.read(4) != bytes(4):
                raise ValueError("Expected NCNN FP32 first weight block")
        info.update(
            input_layout="CHW",
            coordinates="pixel xywh",
            fp16_enabled=False,
            first_weight_block="float32",
        )
    raw = backend(np.zeros((size, size, 3), dtype=np.float32))
    decode(
        raw,
        model.task,
        size,
        (1, 0, 0),
        (size, size),
        conf=model.conf,
        iou=model.iou,
        normalized=backend.normalized,
    )
    info["raw_shape"] = list(raw.shape)
    info["versions"] = {}
    for package in (
        "ultralytics",
        "torch",
        "ncnn",
        "pnnx",
        "ai-edge-litert",
        "tflite-runtime",
        "litert-torch",
        "ai-edge-quantizer",
    ):
        try:
            info["versions"][package] = version(package)
        except PackageNotFoundError:
            continue
    return info


def save_record(target, model, opts, dataset, weights):
    if model.backend.normalized != (opts["format"] == "litert"):
        raise ValueError("Unexpected runtime")
    record = {
        "settings": opts,
        "classes": dataset["classes"],
        "dataset_sha256": dataset["dataset_sha256"],
        "hashes": model.hashes,
        "checkpoint": digest(weights),
        "runtime": runtime_evidence(model),
    }
    if model.task == "pad" and record["runtime"]["raw_shape"][-2] != 4 + len(
        dataset["classes"]
    ):
        raise ValueError("Pad head and dataset class count disagree")
    if opts["quantize"] == 8:
        record["calibration"] = identity(
            [s for s in dataset["samples"] if s["split"] == "train"]
        )
        ts = model.backend.engine.get_tensor_details()
        record["int8_tensors"] = sum(t["dtype"].__name__ == "int8" for t in ts)
        if not record["int8_tensors"]:
            raise ValueError("No INT8 tensors")
    (target / "record.json").write_text(json.dumps(record))


def export(size, fmt, bits):
    if (fmt, bits) not in {("litert", 8), ("ncnn", 32)}:
        raise ValueError("Unsupported format and precision")
    from detector import Detector
    from ultralytics import YOLO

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
                f"path: {root}\ntrain: cal.txt\nval: cal.txt\nnames: {json.dumps(dataset['classes'])}\n"
            )
            opts.update(data=str(yaml))
        model = YOLO(task + ".pt")
        if task == "pad" and model.names != dict(enumerate(dataset["classes"])):
            raise ValueError("Checkpoint and pad class map disagree")
        out = Path(model.export(**opts))
        if out.is_dir():
            for f in out.iterdir():
                if f.suffix in [".bin", ".param", ".yaml"]:
                    shutil.copy(f, target)
            paths.append(target)
        else:
            paths.append(Path(shutil.copy(out, target)))
        model = Detector(task, paths[-1], size, 2, 0.1)
        save_record(target, model, opts, dataset, Path(task + ".pt"))
    p, b = [Detector(t, path, size, 2, 0.1) for t, path in zip(("pad", "bag"), paths)]
    run(lambda im: p(im)["boxes"], lambda im, o=(0, 0): b(im, o)["boxes"], tag)


if __name__ == "__main__":
    import torch

    torch.set_num_threads(2)
    for item in sys.argv[1:]:
        fmt, bits, size = item.split("-")
        export(int(size), fmt, int(bits))
