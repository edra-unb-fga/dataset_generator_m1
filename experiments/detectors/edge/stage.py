"""Build a reproducible Pi development subset. Run from project root."""

import argparse
import hashlib
import io
import json
import random
import zipfile
from pathlib import Path

from pad_designs import CLASSES
from PIL import Image, ImageDraw
from vision_runs import snapshot
from vision_runs.storage import output_root

pad = output_root() / "pad-next"
bag = output_root() / "experiments/lipobag-v3"


def field_image(source):
    # Suppress inset camera views on every frame irrespective of label.
    im = Image.open(source).convert("RGB")
    im.thumbnail((960, 540))
    ImageDraw.Draw(im).rectangle(
        (int(im.width * 0.65), 0, im.width, int(im.height * 0.38)), fill=(117, 117, 117)
    )
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def build(out, designs, checkpoint):
    if designs is None:
        archives = pad
        classes = ["pad"]
        checkpoint = pad / "results/best.pt"
    else:
        archives = designs
        classes = CLASSES
        manifest = json.loads((archives / "designs.json").read_text())
        if manifest["classes"] != classes:
            raise ValueError("Invalid pad class order")
        for name in ("real.zip", "physical.zip", "planar.zip"):
            with (archives / name).open("rb") as stream:
                if (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    != manifest["archives"][name]["sha256"]
                ):
                    raise ValueError("Pad archive mismatch")
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(131226)
    families = json.loads((pad / "real.json").read_text())
    for task, sources, weights in [
        (
            "pad",
            [
                (archives / "real.zip", 512),
                (archives / "physical.zip", 320),
                (archives / "planar.zip", 320),
            ],
            checkpoint,
        ),
        (
            "bag",
            [(bag / "curated.zip", 512), (bag / "synthetic.zip", 640)],
            bag / "lipobag-nano320.pt",
        ),
    ]:
        rows = []
        with zipfile.ZipFile(out / (task + ".zip"), "w") as dest:
            dest.write(weights, task + ".pt")
            for source, n in sources:
                with zipfile.ZipFile(source) as z:
                    for split in ["train", "val", "test"]:
                        if split != "train" and source != sources[0][0]:
                            continue
                        paths = sorted(
                            p
                            for p in z.namelist()
                            if f"images/{split}/" in p and p.endswith(".jpg")
                        )
                        if split == "train":
                            paths = rng.sample(paths, n)
                        for path in paths:
                            stem = Path(path).stem
                            image = z.read(path)
                            labels = z.read(
                                path.replace("images/", "labels/")[:-3] + "txt"
                            )
                            group = stem
                            if source == sources[0][0]:
                                group = (
                                    families[stem]["family"]
                                    if task == "pad"
                                    else stem.rsplit("-", 2)[0]
                                )
                            rows.append(
                                {
                                    "id": stem,
                                    "split": split,
                                    "group": group,
                                    "sha256": hashlib.sha256(image).hexdigest(),
                                    "labels_sha256": hashlib.sha256(labels).hexdigest(),
                                    "source": source.name,
                                    "truth": "positive"
                                    if labels.strip()
                                    else "negative",
                                }
                            )
                            dest.writestr(f"{task}/images/{split}/{stem}.jpg", image)
                            dest.writestr(f"{task}/labels/{split}/{stem}.txt", labels)
            record = snapshot(
                "detect" if task == "pad" else "obb",
                classes if task == "pad" else [task],
                rows,
            )
            dest.writestr(task + "/snapshot.json", json.dumps(record))
            (out / f"{task}.json").write_text(json.dumps(record))
            print(task, len(rows), record["dataset_sha256"])
    with zipfile.ZipFile(out / "field.zip", "w") as z:
        z.write(bag / "field.json", "field.json")
        for name in json.loads((bag / "field.json").read_text()):
            z.writestr("field/" + name, field_image(pad / "diverse/frames" / name))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--legacy-single-pad", action="store_true")
    mode.add_argument("--designs", type=Path)
    parser.add_argument("--pad-checkpoint", type=Path)
    args = parser.parse_args()
    if bool(args.designs) != bool(args.pad_checkpoint):
        parser.error("Use --designs and --pad-checkpoint together")
    build(args.out, args.designs, args.pad_checkpoint)
