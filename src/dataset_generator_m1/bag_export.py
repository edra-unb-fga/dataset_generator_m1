"""Publish a complete Lipobag pilot from sealed BlenderProc scene records."""
from collections import Counter
import json
from pathlib import Path
import random
import shutil
import tempfile

import cv2
import numpy as np
from PIL import Image

from .bag_pilot import NEGATIVES, QUOTAS, context_visible, visible_obb
from .blender_pilot import atomic_json, completed_outputs, digest_file, load_study
from .ownership import CoordinatorLease


def validation_ids(jobs, seed):
    selected = set()
    for kind, amount in {"clean": 7, "outside": 9, "inside": 2, "empty": 1, "bare": 1}.items():
        candidates = sorted(job["id"] for job in jobs if job["bag"]["kind"] == kind)
        selected.update(random.Random(f"{seed}/val/{kind}").sample(candidates, amount))
    return selected


def annotation(path, negative, size):
    with np.load(path/"masks.npz", allow_pickle=False) as masks:
        visible, full = masks["visible"], masks["full"]
    expected = (0 if negative else 1, size[1], size[0])
    if visible.shape != expected or full.shape != expected or visible.dtype != bool or full.dtype != bool:
        raise ValueError(f"Unexpected mask contract: {path}")
    if negative:
        return "", None
    if np.any(visible & ~full) or visible.sum() < .25*full.sum():
        raise ValueError(f"Invalid mask support: {path}")
    corners = visible_obb(visible[0])
    label = "0 " + " ".join(f"{value:.8f}" for value in corners.flat) + "\n"
    pixels = np.asarray(label.split()[1:], dtype=float).reshape(4,2) * size
    edges = np.roll(pixels, -1, axis=0) - pixels
    if abs(edges[0] @ edges[1]) > .001*np.linalg.norm(edges[0])*np.linalg.norm(edges[1]):
        raise ValueError("Serialized OBB is not rectangular")
    if not cv2.isContourConvex(pixels.astype(np.float32)):
        raise ValueError("Invalid OBB winding")
    return label, dict(sides_px=np.linalg.norm(edges[:2], axis=1).tolist(),
                       visible_pixels=int(visible.sum()), visible_fraction=float(visible.sum()/full.sum()))


def export(root, output):
    root, output = Path(root), Path(output)
    if not root.is_dir():
        raise FileNotFoundError(root)
    with CoordinatorLease(root):
        return _export_locked(root, output)


def _export_locked(root, output):
    if output.exists():
        raise FileExistsError(output)
    study = load_study(root)
    if "bag_library" not in study["contract"]:
        raise ValueError("Not a Lipobag study")
    rows = completed_outputs(root, study)
    counts = Counter(job["bag"]["kind"] for job, _, result in rows if result["status"]=="accepted")
    if counts != QUOTAS or len(rows) != len(study["jobs"]):
        raise ValueError(f"Incomplete accepted mix: {counts}")
    validation = validation_ids(study["jobs"], study["config"]["seed"])
    manifest = dict(study=study["identity"], counts=counts, class_name="Lipobag",
                    library=study["contract"]["bag_library"]["files"], rows=[])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        package = Path(temp)/"obb"
        for split in ["train", "val"]:
            for kind in ["images", "labels", "masks"]:
                (package/kind/split).mkdir(parents=True)
        for job, path, result in rows:
            spec = job["bag"]
            negative = spec["kind"] in NEGATIVES
            placement = result["placement_diagnostics"]
            if len(placement["targets"]) != int(not negative) or len(placement["panels"]) != int(spec["kind"]!="bare"):
                raise ValueError("Wrong number of targets or pads")
            if len(placement["props"]) != len(spec["props"]) or not context_visible(spec, placement):
                raise ValueError("Missing scene context")
            split = "val" if job["id"] in validation else "train"
            name = job["id"]
            with Image.open(path/"rgb.png") as image:
                size = image.size
                image.verify()
            if list(size) != study["config"]["resolution"]:
                raise ValueError("Unexpected image size")
            label, stats = annotation(path, negative, size)
            shutil.copyfile(path/"rgb.png", package/"images"/split/(name+".png"))
            shutil.copyfile(path/"masks.npz", package/"masks"/split/(name+".npz"))
            (package/"labels"/split/(name+".txt")).write_text(label)
            manifest["rows"].append(dict(id=name, split=split, seed=job["seed"], bag=spec,
                measurement=stats, hashes=result["files"], attempts=len(result["attempts"]),
                lighting=job["selected_lighting"], ground=job["ground_index"],
                camera=result["renderer_settings"]["camera_to_world_opengl"],
                intrinsics=result["intrinsics_K_before_distortion"], context=placement["context_pixels"]))
        (package/"data.yaml").write_text("train: images/train\nval: images/val\nnames: [Lipobag]\n")
        (package/"manifest.json").write_text(json.dumps(manifest, indent=2))
        # Freeze before publication so a crash cannot leave a mutable published study.
        atomic_json(root / "obb-export.json", {
            "study": study["identity"],
            "manifest_sha256": digest_file(package / "manifest.json"),
        })
        package.rename(output)
    return counts
