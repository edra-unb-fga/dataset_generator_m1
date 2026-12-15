"""Recover the two design IDs from the archived pad-next study, preserving boxes."""

import argparse
import hashlib
import json
import math
import random
import zipfile
from pathlib import Path

CLASSES = ["landing_base", "takeoff_base"]
# Exact artwork used by the archived renderer. Unknown artwork needs a new mapping.
ARTWORK = {
    "cd0b624318f6a488c2cbf2a2a7648865ea10c5c0b590a190ebe487711e1a6058": 0,
    "24eeb469a790b60976aa560b9d706d7a4bc143e5e114dfd0872370be6c8a7b89": 1,
}


def relabel(original, objects):
    """The old exporter iterated the manifest in order. Never guess lost indices."""
    result = []
    for line, (category, expected) in zip(
        original.decode().splitlines(), objects, strict=True
    ):
        old, *coords = line.split()
        if old != "0" or category not in (0, 1) or len(coords) != 4:
            raise ValueError("Invalid archived pad label or category")
        box = list(map(float, coords))
        if not all(0 <= x <= 1 for x in box) or min(box[2:]) <= 0:
            raise ValueError("Invalid box")
        if expected is not None and not all(
            math.isclose(x, y, rel_tol=0, abs_tol=1e-6)
            for x, y in zip(box, expected, strict=True)
        ):
            raise ValueError("Metadata and label order disagree")
        result.append(f"{category} " + " ".join(coords))
    return "\n".join(result).encode()


def index(source):
    real = json.loads((source / "real.json").read_text())
    planar = json.loads((source / "planar.json").read_text())
    rows = {}
    for key, row in real.items():
        if key != "rf_" + row["digest"][:20]:
            raise ValueError("Real image identity mismatch")
        split = {"valid": "val", "train": "train"}[row["split"]]
        rows[split, key] = [(int(o["category"]), o["box"]) for o in row["objects"]]
    with (source / "pool/samples.jsonl").open() as journal:
        for line in journal:
            r = json.loads(line)
            key = f"p_{r['slot']:05d}"
            if key not in planar:
                continue
            split, path, _ = planar[key]
            if r["image_path"] != path or (split, key) in rows:
                raise ValueError("Planar sample identity mismatch")
            rows[split, key] = [
                (ARTWORK[o["source_content_hash"]], o["normalized_bbox"])
                for o in r["annotations"]
            ]
    return rows


def training_mix(destination):
    """Reproduce the v2 fine-tune split, keeping the real validation roster fixed."""
    rng = random.Random(1212)
    target = destination / "design.zip"
    with zipfile.ZipFile(target, "x") as out:
        for part, count in [("real", 1055), ("physical", 993), ("planar", 2048)]:
            with zipfile.ZipFile(destination / (part + ".zip")) as archive:
                paths = sorted(
                    n for n in archive.namelist() if n.startswith("images/train/")
                )
                chosen = sorted(rng.sample(paths, count))
                if part == "real":
                    chosen.extend(
                        sorted(
                            n for n in archive.namelist() if n.startswith("images/val/")
                        )
                    )
                for image in chosen:
                    label = image.replace("images/", "labels/")[:-4] + ".txt"
                    for name in (image, label):
                        out.writestr(
                            zipfile.ZipInfo(name),
                            archive.read(name),
                            compress_type=zipfile.ZIP_DEFLATED,
                            compresslevel=1,
                        )
    return target


def restore(source, destination):
    """Create new archives. Original files and the evaluation split stay intact."""
    rows = index(source)
    destination.mkdir(parents=True, exist_ok=False)
    audit = {"classes": CLASSES, "archives": {}}
    for part in ("real", "physical", "planar"):
        filename = part + ".zip"
        target = destination / filename
        counts = {"train": [0, 0], "val": [0, 0]}
        with (
            zipfile.ZipFile(source / filename) as old,
            zipfile.ZipFile(target, "x") as new,
        ):
            for name in sorted(old.namelist()):
                if not name.startswith("images/") or not name.endswith(".jpg"):
                    continue
                _, split, image = name.split("/")
                stem = Path(image).stem
                label = f"labels/{split}/{stem}.txt"
                if part == "physical":
                    job = json.loads(old.read(f"metadata/{split}/{stem}.json"))["job"]
                    objects = [
                        (ARTWORK[o["source_sha256"]], None)
                        for o in job["scene"]["objects"]
                    ]
                else:
                    objects = rows.pop((split, stem))
                data = relabel(old.read(label), objects)
                for category, _ in objects:
                    counts[split][category] += 1
                for path, content in [(name, old.read(name)), (label, data)]:
                    new.writestr(
                        zipfile.ZipInfo(path),
                        content,
                        compress_type=zipfile.ZIP_DEFLATED,
                    )
        if not all(all(v) for v in counts.values()):
            raise ValueError(f"Missing design in {part}")
        with target.open("rb") as stream:
            audit["archives"][filename] = {
                "boxes": counts,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }
    if rows:
        raise ValueError("Unmatched source metadata")
    (destination / "designs.json").write_text(json.dumps(audit, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-mix", action="store_true")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    restore(args.source, args.destination)
    if args.training_mix:
        training_mix(args.destination)
