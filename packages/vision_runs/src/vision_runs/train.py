"""Optional single-device Ultralytics adapter. Requires a staged YOLO snapshot."""

import hashlib
import json
import platform
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import digest, identity, snapshot


def source_record():
    """Fingerprint the executing package, including installs with no Git checkout."""
    folder = Path(__file__).resolve().parent
    lock = folder.parents[1] / "uv.lock"
    record = {
        "files": {p.name: digest(p) for p in sorted(folder.glob("*.py"))},
        "replay_lock_sha256": None,
        "revision": None,
    }
    if folder.parent.name != "src" or not lock.is_file():
        return record
    record["replay_lock_sha256"] = digest(lock)

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(folder), *args], stderr=subprocess.DEVNULL
        )

    try:
        git("ls-files", "--error-unmatch", "train.py")
        record["revision"] = git("rev-parse", "HEAD").decode().strip()
        record["patch_sha256"] = hashlib.sha256(
            git("diff", "--binary", "HEAD", "--", ".")
        ).hexdigest()
        record["untracked"] = {
            name: record["files"][name]
            for name in git("ls-files", "--others", "--exclude-standard", "-z")
            .decode()
            .split("\0")
            if name in record["files"]
        }
    except (OSError, subprocess.CalledProcessError):
        pass
    return record


def verify(root):
    root = root.resolve()
    data = json.loads((root / "snapshot.json").read_text())
    if snapshot(data["task"], data["classes"], data["samples"]) != data:
        raise ValueError("Modified snapshot")
    files = {"train": [], "val": []}
    seen = set()
    for s in data["samples"]:
        split = s["split"]
        if split not in files:
            continue
        if s["sha256"] in seen:
            raise ValueError("Duplicate training or validation content")
        seen.add(s["sha256"])
        stem = s["id"]
        if Path(stem).name != stem or s["truth"] not in ("positive", "negative"):
            raise ValueError("Invalid training row")
        candidates = [
            root / "images" / split / (stem + suffix) for suffix in (".jpg", ".png")
        ]
        images = [path for path in candidates if path.is_file()]
        if len(images) != 1:
            raise ValueError("Expected exactly one JPG or PNG per training row")
        img = images[0]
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


def mirror_warnings(spec):
    """Flag flips unless the recipe states that mirrored objects keep their label.

    Ultralytics flips half of all images left-right when fliplr is omitted. A mirrored
    dial shows another reading but keeps its original class.
    """
    safe = spec.get("mirror_safe")
    if safe is not None and type(safe) is not bool:
        raise ValueError("mirror_safe must be true or false")
    args = spec["args"]
    flips = {k: args.get(k, d) for k, d in (("fliplr", 0.5), ("flipud", 0.0))}
    active = ", ".join(f"{k}={v}" for k, v in flips.items() if v)
    if safe or not active:
        return []
    reason = (
        "the recipe says mirrored objects change meaning"
        if safe is False
        else "the recipe does not state mirror_safe"
    )
    return [f"Training mirrors images ({active}) but {reason}"]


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
    if args.get("single_cls") or args.get("classes") is not None:
        raise ValueError("Recipe cannot collapse or filter the snapshot class map")
    if reserved.intersection(args):
        raise ValueError("Recipe overrides adapter-owned settings")
    device = args.get("device", "cpu")
    if type(device) not in (str, int) or not re.fullmatch(
        r"cpu|mps|(?:cuda:)?[0-9]+", str(device)
    ):
        raise ValueError("Training expects a single device")
    notes = mirror_warnings(spec)
    for note in notes:
        print("WARNING:", note, file=sys.stderr)
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    record = {
        "schema_version": 1,
        "warnings": notes,
        "recipe": spec,
        "recipe_sha256": identity(spec),
        "python": platform.python_version(),
        "command": sys.argv,
        "adapter": digest(__file__),
        "source": source_record(),
        "device": device,
        "selected_epoch": None,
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

        def saved(trainer):
            if trainer.fitness is not None and trainer.best_fitness == trainer.fitness:
                record["selected_epoch"] = trainer.epoch + 1
                write()

        model.add_callback("on_model_save", saved)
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
        if model.names != dict(enumerate(data["classes"])):
            raise ValueError("Trained class map disagrees with the snapshot")
        record.update(
            classes=data["classes"],
            effective=vars(model.trainer.args),
            best_sha256=digest(best),
            status="complete",
            selection="Ultralytics validation fitness",
        )
    except BaseException as exc:
        record.update(status="failed", error=str(exc), traceback=traceback.format_exc())
        raise
    finally:
        record["seconds"] = time.monotonic() - start
        write()
