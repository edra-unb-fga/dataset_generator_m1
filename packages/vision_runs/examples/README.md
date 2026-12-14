# Synthetic Replay Examples

Portable, zero-dependency examples for `vision-runs` using deterministic synthetic metadata and predictions (no private data or external runtime dependencies).

What [synthetic_replay.py](./synthetic_replay.py) demonstrates:

- **Both tasks**: `detect` (normalized `XYXY` boxes) and `obb` (four ordered convex corners, including corners extending outside `[0, 1]`).
- **Explicit empty predictions**: every image in the snapshot appears once in each run receipt, using `"detections": []` for negative or missed frames.
- **Split-isolated groups**: samples within the same split can share a group (`session-a` in `val`, `capture-b` in `test`), while distinct splits use distinct groups.
- **Deterministic output**: hashes are derived from `vision_runs.identity`, and running the generator into separate directories produces byte-for-byte identical JSON files and stdout summaries.

## Generate, Replay, and Compare

Run from the repository root (if you installed `pip install ./packages/vision_runs`, omit `PYTHONPATH` and replace `python3 -m vision_runs` with `vision-runs`):

```sh
export PYTHONPATH="$PWD/packages/vision_runs/src"
out="$(mktemp -d)"

python3 packages/vision_runs/examples/synthetic_replay.py "$out"

# Detect: replay baseline and compare baseline vs. candidate
python3 -m vision_runs replay "$out/detect.dataset.json" "$out/detect.baseline.run.json"
python3 -m vision_runs compare "$out/detect.dataset.json" "$out/detect.baseline.run.json" "$out/detect.candidate.run.json"
python3 -m vision_runs compare "$out/detect.dataset.json" "$out/detect.baseline.run.json" "$out/detect.candidate.run.json" --threshold 0.5

# OBB: replay baseline and compare baseline vs. candidate
python3 -m vision_runs replay "$out/obb.dataset.json" "$out/obb.baseline.run.json"
python3 -m vision_runs compare "$out/obb.dataset.json" "$out/obb.baseline.run.json" "$out/obb.candidate.run.json"
python3 -m vision_runs compare "$out/obb.dataset.json" "$out/obb.baseline.run.json" "$out/obb.candidate.run.json" --threshold 0.5
```

`replay` and `compare` verify dataset/run hashes, image coverage, class IDs, and box geometry, and report detection counts at the requested score threshold. Use a task scorer for precision and recall.

## Expected Counts

| Task | Run | Threshold `0.25` (`images` / `empty` / `detections`) | Threshold `0.5` (`images` / `empty` / `detections`) |
| --- | --- | --- | --- |
| `detect` | `detect.baseline.run.json` | `3` / `1` / `2` | `3` / `2` / `1` |
| `detect` | `detect.candidate.run.json` | `3` / `1` / `3` | `3` / `1` / `3` |
| `obb` | `obb.baseline.run.json` | `3` / `2` / `1` | `3` / `2` / `1` |
| `obb` | `obb.candidate.run.json` | `3` / `1` / `2` | `3` / `2` / `1` |

## Run Tests

```sh
PYTHONPATH="$PWD/packages/vision_runs/src" python3 -m unittest discover -s packages/vision_runs/tests -v
```
