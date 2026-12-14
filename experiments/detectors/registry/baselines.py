"""Import previous predictions without trusting video overlays as labels."""

import functools
import hashlib
import json
import operator
import sys
import zipfile
from pathlib import Path

from PIL import Image
from vision_runs import digest, receipt, replay, snapshot
from vision_runs.storage import output_root


def save(root, name, dataset, weights, rows, settings):
    run = receipt(dataset, digest(weights), settings, rows)
    for suffix, record in [("dataset", dataset), ("run", run)]:
        (root / f"{name}.{suffix}.json").write_text(json.dumps(record, sort_keys=True))
    print(name, replay(dataset, run))


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    pad = output_root() / "pad-next"
    raw = json.loads((pad / "results/predictions.json").read_text())["Mixed 3D · 320"]
    images, rows = [], []
    for f in sorted((pad / "diverse/frames").glob("*.jpg")):
        with Image.open(f) as im:
            w, h = im.size
        images.append(
            {
                "id": f.name,
                "split": "review",
                "group": f.name.split("_")[0],
                "sha256": digest(f),
                "dimensions": [w, h],
                "truth": "unreviewed",
            }
        )
        det = [
            dict(box=[x / w, y / h, r / w, b / h], score=s, **{"class": int(c)})
            for x, y, r, b, s, c in raw[f.name]
        ]
        rows.append({"id": f.name, "detections": det})
    if set(raw) != {s["id"] for s in images}:
        raise ValueError("Pad coverage")
    save(
        out,
        "pad",
        snapshot("detect", ["pad"], images),
        pad / "results/best.pt",
        rows,
        {"imgsz": 320, "source": "pad-next", "geometry": "xyxy", "purpose": "review"},
    )
    bag = output_root() / "experiments/lipobag-v3"
    images = []
    sha = lambda b: hashlib.sha256(b).hexdigest()
    with zipfile.ZipFile(bag / "curated.zip") as z:
        for n in sorted(z.namelist()):
            if n.startswith("real/images/test/"):
                label = z.read(n.replace("/images/", "/labels/")[:-3] + "txt")
                images.append(
                    {
                        "id": Path(n).name,
                        "split": "test",
                        "group": Path(n).stem.rsplit("-", 2)[0],
                        "sha256": sha(z.read(n)),
                        "labels_sha256": sha(label),
                        "truth": "roboflow-v9",
                    }
                )
    dataset = snapshot("obb", ["Lipobag"], images)
    with zipfile.ZipFile(bag / "holdout.zip") as z:
        for k in ("nano320", "small448"):
            rows = []
            for r in json.loads(z.read(k + "/pred.json")):
                if r["group"] != "base":
                    continue
                det = [
                    {
                        "class": 0,
                        "score": s,
                        "box": functools.reduce(operator.iadd, box, []),
                    }
                    for box, s in zip(r["boxes"], r["conf"], strict=True)
                ]
                rows.append({"id": r["image"], "detections": det})
            save(
                out,
                k,
                dataset,
                bag / f"lipobag-{k}.pt",
                rows,
                {"imgsz": int(k[-3:]), "source": "lipobag-v3", "geometry": "corners"},
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
