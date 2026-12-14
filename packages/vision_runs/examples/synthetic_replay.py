"""Portable synthetic replay and comparison example for vision_runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from vision_runs import compare, identity, receipt, replay, snapshot

TASK_SPECS: dict[str, dict[str, Any]] = {
    "detect": {
        "classes": ["marker", "cone"],
        "samples": [
            {
                "id": "det-001",
                "split": "val",
                "group": "session-a",
                "truth": "positive",
                "dimensions": [640, 480],
            },
            {
                "id": "det-002",
                "split": "val",
                "group": "session-a",
                "truth": "positive",
                "dimensions": [640, 480],
            },
            {
                "id": "det-003",
                "split": "test",
                "group": "session-b",
                "truth": "negative",
                "dimensions": [640, 480],
            },
        ],
        "runs": {
            "baseline": {
                "settings": {
                    "geometry": "xyxy",
                    "imgsz": 320,
                    "model": "synthetic-detect-v1",
                },
                "rows": [
                    {
                        "id": "det-001",
                        "detections": [
                            {"class": 0, "box": [0.1, 0.2, 0.45, 0.65], "score": 0.88},
                            {"class": 1, "box": [0.55, 0.3, 0.8, 0.7], "score": 0.2},
                        ],
                    },
                    {
                        "id": "det-002",
                        "detections": [
                            {"class": 0, "box": [0.25, 0.15, 0.5, 0.55], "score": 0.42},
                        ],
                    },
                    {"id": "det-003", "detections": []},
                ],
            },
            "candidate": {
                "settings": {
                    "geometry": "xyxy",
                    "imgsz": 448,
                    "model": "synthetic-detect-v2",
                },
                "rows": [
                    {
                        "id": "det-001",
                        "detections": [
                            {
                                "class": 0,
                                "box": [0.11, 0.19, 0.44, 0.64],
                                "score": 0.93,
                            },
                            {
                                "class": 1,
                                "box": [0.54, 0.31, 0.81, 0.69],
                                "score": 0.62,
                            },
                        ],
                    },
                    {
                        "id": "det-002",
                        "detections": [
                            {
                                "class": 0,
                                "box": [0.24, 0.16, 0.49, 0.54],
                                "score": 0.78,
                            },
                        ],
                    },
                    {"id": "det-003", "detections": []},
                ],
            },
        },
    },
    "obb": {
        "classes": ["parcel"],
        "samples": [
            {
                "id": "obb-001",
                "split": "val",
                "group": "capture-a",
                "truth": "positive",
                "dimensions": [640, 480],
            },
            {
                "id": "obb-002",
                "split": "test",
                "group": "capture-b",
                "truth": "positive",
                "dimensions": [640, 480],
            },
            {
                "id": "obb-003",
                "split": "test",
                "group": "capture-b",
                "truth": "negative",
                "dimensions": [640, 480],
            },
        ],
        "runs": {
            "baseline": {
                "settings": {
                    "geometry": "corners",
                    "imgsz": 320,
                    "model": "synthetic-obb-v1",
                },
                "rows": [
                    {
                        "id": "obb-001",
                        "detections": [
                            {
                                "class": 0,
                                "box": [0.35, 0.3, 0.67, 0.46, 0.55, 0.7, 0.23, 0.54],
                                "score": 0.81,
                            },
                        ],
                    },
                    {"id": "obb-002", "detections": []},
                    {"id": "obb-003", "detections": []},
                ],
            },
            "candidate": {
                "settings": {
                    "geometry": "corners",
                    "imgsz": 448,
                    "model": "synthetic-obb-v2",
                },
                "rows": [
                    {
                        "id": "obb-001",
                        "detections": [
                            {
                                "class": 0,
                                "box": [0.36, 0.31, 0.68, 0.47, 0.56, 0.71, 0.24, 0.55],
                                "score": 0.9,
                            },
                        ],
                    },
                    {
                        "id": "obb-002",
                        "detections": [
                            {
                                "class": 0,
                                "box": [
                                    -0.02,
                                    -0.02,
                                    0.22,
                                    0.1,
                                    0.14,
                                    0.26,
                                    -0.1,
                                    0.14,
                                ],
                                "score": 0.44,
                            },
                        ],
                    },
                    {"id": "obb-003", "detections": []},
                ],
            },
        },
    },
}


def _build_task_bundle(task: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Construct a verified snapshot and baseline/candidate receipts for one task."""
    samples = [
        {
            **sample,
            "sha256": identity(
                {"kind": "synthetic-image", "task": task, "id": sample["id"]}
            ),
            "labels_sha256": identity(
                {
                    "kind": "synthetic-label",
                    "task": task,
                    "id": sample["id"],
                    "truth": sample["truth"],
                }
            ),
        }
        for sample in spec["samples"]
    ]
    dataset = snapshot(task, spec["classes"], samples)
    bundle: dict[str, Any] = {"dataset": dataset}
    for run_name, run_spec in spec["runs"].items():
        checkpoint = identity(
            {"kind": "synthetic-checkpoint", "name": f"{task}-{run_name}-v1"}
            if run_name == "baseline"
            else {"kind": "synthetic-checkpoint", "name": f"{task}-{run_name}-v2"}
        )
        bundle[run_name] = receipt(
            dataset,
            checkpoint,
            run_spec["settings"],
            run_spec["rows"],
        )
    return bundle


def build_examples() -> dict[str, dict[str, Any]]:
    """Build deterministic detect and OBB snapshots and run receipts in memory."""
    return {task: _build_task_bundle(task, spec) for task, spec in TASK_SPECS.items()}


def write_examples(output_dir: Path, threshold: float = 0.25) -> dict[str, Any]:
    """Validate synthetic runs at threshold, write deterministic JSON files, and return summaries."""
    examples = build_examples()
    summary: dict[str, Any] = {}
    records_to_write: list[tuple[str, dict[str, Any]]] = []

    for task, bundle in examples.items():
        dataset = bundle["dataset"]
        baseline = bundle["baseline"]
        candidate = bundle["candidate"]

        replay_summary = replay(dataset, baseline, threshold=threshold)
        compare_summary = compare(dataset, baseline, candidate, threshold=threshold)

        filenames = {
            "dataset": f"{task}.dataset.json",
            "baseline": f"{task}.baseline.run.json",
            "candidate": f"{task}.candidate.run.json",
        }
        records_to_write.extend(
            [
                (filenames["dataset"], dataset),
                (filenames["baseline"], baseline),
                (filenames["candidate"], candidate),
            ]
        )
        summary[task] = {
            "dataset_sha256": dataset["dataset_sha256"],
            "files": filenames,
            "replay": replay_summary,
            "compare": compare_summary,
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    if any((output_dir / filename).exists() for filename, _ in records_to_write):
        raise FileExistsError("Use a fresh example output directory")
    for filename, record in records_to_write:
        (output_dir / filename).write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    return summary


def main(argv: list[str] | None = None) -> int:
    """CLI entry point to emit synthetic detect/OBB datasets and run receipts."""
    parser = argparse.ArgumentParser(
        description="Write deterministic synthetic detect and OBB replay examples for vision_runs."
    )
    parser.add_argument(
        "output_dir",
        type=Path,
        help="Directory where synthetic snapshot and run JSON files will be written.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.25,
        help="Score threshold in [0, 1] used for the printed replay/compare summary.",
    )
    args = parser.parse_args(argv)
    try:
        summary = write_examples(args.output_dir, threshold=args.threshold)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
