"""Optional single-device Ultralytics adapter. Requires a staged YOLO snapshot."""

import json
import platform
import sys
import time
from pathlib import Path

from . import digest, identity, snapshot


def verify(root):
    root = root.resolve()
    data = json.loads((root / "snapshot.json").read_text())
    if snapshot(data["task"], data["classes"], data["samples"]) != data:
        raise ValueError("Modified snapshot")
    files = {"train": [], "val": []}
    for s in data["samples"]:
        split = s["split"]
        if split not in files:
            continue
        stem = s["id"]
        if Path(stem).name != stem or s["truth"] not in ("positive", "negative"):
            raise ValueError("Invalid training row")
        img = root / "images" / split / (stem + ".jpg")
        label = root / "labels" / split / (stem + ".txt")
        if img.resolve() != img or label.resolve() != label:
            raise ValueError("Staged images and labels must not use symlinks")
        if digest(img) != s["sha256"] or digest(label) != s["labels_sha256"]:
            raise ValueError("Content mismatch")
        if bool(label.read_bytes().strip()) != (s["truth"] == "positive"):
            raise ValueError("Label state mismatch")
        files[split].append(str(img))
    if not all(files.values()):
        raise ValueError("Missing training or validation data")
    return data, files


def train(root, weights, recipe, out):
    data, files = verify(root.resolve())
    spec = json.loads(recipe.read_text())
    if (
        digest(weights) != spec["checkpoint"]
        or data["dataset_sha256"] != spec["dataset"]
    ):
        raise ValueError("Recipe mismatch")
    args = spec["args"]
    reserved = {
        "resume",
        "data",
        "project",
        "name",
        "model",
        "cfg",
        "save_dir",
        "task",
        "mode",
        "trainer",
    }
    if reserved.intersection(args):
        raise ValueError("Recipe overrides adapter-owned settings")
    device = args.get("device", "cpu")
    if not isinstance(device, (str, int)) or "," in str(device) or "[" in str(device):
        raise ValueError("Training expects a single device")
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    record = {
        "schema_version": 1,
        "recipe": spec,
        "recipe_sha256": identity(spec),
        "python": platform.python_version(),
        "command": sys.argv,
        "adapter": digest(__file__),
        "status": "started",
    }
    start = time.monotonic()

    def write():
        temp = out / "status.tmp"
        temp.write_text(json.dumps(record, indent=2, default=str))
        temp.replace(out / "status.json")

    write()
    try:
        import torch
        import ultralytics

        if ultralytics.__version__ != spec["ultralytics"]:
            raise ValueError("Ultralytics version mismatch")
        config = {"path": str(out), "names": data["classes"]}
        for split, paths in files.items():
            dest = out / (split + ".txt")
            dest.write_text("\n".join(paths) + "\n")
            config[split] = str(dest)
        yaml = out / "data.yaml"
        yaml.write_text(json.dumps(config))
        model = ultralytics.YOLO(str(weights))
        if model.task != data["task"]:
            raise ValueError("Task mismatch")
        record.update(
            torch=torch.__version__,
            gpu=torch.cuda.get_device_name() if torch.cuda.is_available() else None,
        )
        write()
        model.train(
            data=str(yaml),
            project=str(out),
            name="fit",
            device=device,
            **{k: v for k, v in args.items() if k != "device"},
        )
        best = model.trainer.best
        if best.resolve() != out / "fit/weights/best.pt":
            raise ValueError("Unexpected checkpoint")
        record.update(
            effective=vars(model.trainer.args),
            best_sha256=digest(best),
            status="complete",
            selection="Ultralytics validation fitness",
        )
    except BaseException as exc:
        record.update(status="failed", error=str(exc))
        raise
    finally:
        record["seconds"] = time.monotonic() - start
        write()
