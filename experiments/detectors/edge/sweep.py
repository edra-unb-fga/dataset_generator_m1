"""Compare thresholds on archived scores. Keep background probes separate."""

import json
import sys
import zipfile
from pathlib import Path

from score import evaluate


def sweep(root):
    with zipfile.ZipFile(root / "field.zip") as z:
        field = json.loads(z.read("field.json"))
    grass = json.loads((root / "grass.json").read_text())
    out = {}
    for task in ("pad", "bag"):
        with zipfile.ZipFile(root / (task + ".zip")) as z:
            for tag in sorted(grass):
                name = "tuned_ncnn192" if tag == "tuned192" else tag
                path = root / "results" / f"{name}-{task}.json"
                if not path.exists():
                    continue
                rows = json.loads(path.read_text())
                expected = {n for n in z.namelist() if "/images/val/" in n}
                if task == "bag":
                    expected.update("field/" + n for n in field)
                if not expected or set(rows) != expected:
                    raise ValueError(f"Incomplete prediction coverage in {path}")
                values = {}
                for t in (0.15, 0.25, 0.4, 0.5, 0.6, 0.7):
                    s = evaluate(rows, z, field, "full", t)
                    alarms = (
                        sum(
                            any(d["score"] >= t for d in row["detections"])
                            for row in grass[tag].values()
                        )
                        if task == "pad"
                        else s["alarms"]
                    )
                    values[str(t)] = {
                        "tp": s["tp"],
                        "fp": s["fp"],
                        "alarm_frames": alarms,
                    }
                out[path.stem] = values
                print(path.stem, *[tuple(v.values()) for v in values.values()])
    (root / "thresholds.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    sweep(Path(sys.argv[1]))
