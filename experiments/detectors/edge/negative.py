"""Visual probe only. The grass recordings have HUD graphics and correlated frames."""

import json
import sys
from pathlib import Path

import cv2
from detector import Detector
from vision_runs import digest
from vision_runs.storage import output_root


def check(root):
    files = json.loads(
        (output_root() / "experiments/lipobag-v3/candidates.json").read_text()
    )
    # Reviewed thumbnails. Exclude frames 102 and 103 with visible pad edges.
    paths = [
        (output_root() / "pad-next/diverse/frames") / Path(files[i]).name
        for i in (*range(64, 78), *range(96, 102))
    ]
    out = {}
    for path in sorted((root / "models").glob("*/pad")):
        model = next(path.glob("*.tflite"), path)
        size = int(path.parent.name[-3:])
        d = Detector("pad", model, size, 2, 0.1)
        rows = {
            str(f.name): {
                "sha256": digest(f),
                "detections": d(cv2.imread(str(f)))["boxes"],
            }
            for f in paths
        }
        out[path.parent.name] = rows
        print(
            path.parent.name,
            sum(
                any(item["score"] >= 0.25 for item in row["detections"])
                for row in rows.values()
            ),
            len(rows),
        )
    (root / "grass.json").write_text(json.dumps(out))


if __name__ == "__main__":
    check(Path(sys.argv[1]))
