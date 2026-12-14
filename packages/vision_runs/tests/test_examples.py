import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from vision_runs import compare, receipt, replay, snapshot

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PACKAGE_ROOT / "src"
EXAMPLE_SCRIPT = PACKAGE_ROOT / "examples" / "synthetic_replay.py"
EXAMPLE_README = PACKAGE_ROOT / "examples" / "README.md"
EXPECTED_FILES = (
    "detect.dataset.json",
    "detect.baseline.run.json",
    "detect.candidate.run.json",
    "obb.dataset.json",
    "obb.baseline.run.json",
    "obb.candidate.run.json",
)


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing}" if existing else str(SRC_DIR)
    return env


def _run_python(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        check=False,
        text=True,
        env=_subprocess_env(),
    )


class SyntheticExamplesTests(unittest.TestCase):
    def test_deterministic_generation(self):
        with (
            tempfile.TemporaryDirectory() as tmp_a,
            tempfile.TemporaryDirectory() as tmp_b,
        ):
            dir_a = Path(tmp_a)
            dir_b = Path(tmp_b)

            res_a = _run_python([str(EXAMPLE_SCRIPT), str(dir_a)])
            res_b = _run_python([str(EXAMPLE_SCRIPT), str(dir_b)])

            self.assertEqual(res_a.returncode, 0, res_a.stderr)
            self.assertEqual(res_b.returncode, 0, res_b.stderr)
            self.assertEqual(res_a.stdout, res_b.stdout)
            json.loads(res_a.stdout)

            files_a = sorted(p.name for p in dir_a.iterdir())
            files_b = sorted(p.name for p in dir_b.iterdir())
            self.assertEqual(files_a, sorted(EXPECTED_FILES))
            self.assertEqual(files_b, sorted(EXPECTED_FILES))

            for filename in EXPECTED_FILES:
                self.assertEqual(
                    (dir_a / filename).read_bytes(),
                    (dir_b / filename).read_bytes(),
                    f"Non-deterministic bytes in {filename}",
                )

    def test_detect_and_obb_contracts(self):
        expected_counts = {
            "detect": {
                0.25: (
                    {"empty": 1, "detections": 2, "images": 3},
                    {"empty": 1, "detections": 3, "images": 3},
                ),
                0.5: (
                    {"empty": 2, "detections": 1, "images": 3},
                    {"empty": 1, "detections": 3, "images": 3},
                ),
            },
            "obb": {
                0.25: (
                    {"empty": 2, "detections": 1, "images": 3},
                    {"empty": 1, "detections": 2, "images": 3},
                ),
                0.5: (
                    {"empty": 2, "detections": 1, "images": 3},
                    {"empty": 2, "detections": 1, "images": 3},
                ),
            },
        }

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            res = _run_python([str(EXAMPLE_SCRIPT), str(out)])
            self.assertEqual(res.returncode, 0, res.stderr)

            records = {
                name: json.loads((out / name).read_text(encoding="utf-8"))
                for name in EXPECTED_FILES
            }

            for task in ("detect", "obb"):
                dataset = records[f"{task}.dataset.json"]
                baseline = records[f"{task}.baseline.run.json"]
                candidate = records[f"{task}.candidate.run.json"]

                self.assertEqual(dataset["task"], task)
                self.assertEqual(
                    snapshot(dataset["task"], dataset["classes"], dataset["samples"]),
                    dataset,
                )

                sample_ids = [s["id"] for s in dataset["samples"]]
                for run in (baseline, candidate):
                    self.assertEqual(
                        receipt(
                            dataset,
                            run["checkpoint_sha256"],
                            run["settings"],
                            run["predictions"],
                        ),
                        run,
                    )
                    self.assertEqual(run["dataset_sha256"], dataset["dataset_sha256"])
                    self.assertEqual(
                        sorted(r["id"] for r in run["predictions"]),
                        sorted(sample_ids),
                    )
                    self.assertTrue(
                        any(r["detections"] == [] for r in run["predictions"])
                    )

                self.assertNotEqual(baseline["run_sha256"], candidate["run_sha256"])

                for threshold, (exp_base, exp_cand) in expected_counts[task].items():
                    rep_base = replay(dataset, baseline, threshold=threshold)
                    cmp_runs = compare(
                        dataset, baseline, candidate, threshold=threshold
                    )
                    self.assertEqual(cmp_runs[0], rep_base)
                    for key, value in exp_base.items():
                        self.assertEqual(rep_base[key], value)
                    for key, value in exp_cand.items():
                        self.assertEqual(cmp_runs[1][key], value)

            obb_candidate_boxes = [
                det["box"]
                for row in records["obb.candidate.run.json"]["predictions"]
                for det in row["detections"]
            ]
            self.assertTrue(
                any(
                    len(box) == 8 and any(coord < 0 or coord > 1 for coord in box)
                    for box in obb_candidate_boxes
                )
            )

    def test_cli_replay_and_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            gen = _run_python([str(EXAMPLE_SCRIPT), str(out)])
            self.assertEqual(gen.returncode, 0, gen.stderr)

            for task in ("detect", "obb"):
                ds_path = out / f"{task}.dataset.json"
                base_path = out / f"{task}.baseline.run.json"
                cand_path = out / f"{task}.candidate.run.json"

                dataset = json.loads(ds_path.read_text(encoding="utf-8"))
                baseline = json.loads(base_path.read_text(encoding="utf-8"))
                candidate = json.loads(cand_path.read_text(encoding="utf-8"))

                rep_cli = _run_python(
                    ["-m", "vision_runs", "replay", str(ds_path), str(base_path)]
                )
                self.assertEqual(rep_cli.returncode, 0, rep_cli.stderr)
                self.assertEqual(json.loads(rep_cli.stdout), replay(dataset, baseline))

                for threshold, extra in [(0.25, []), (0.5, ["--threshold", "0.5"])]:
                    cmp_cli = _run_python(
                        [
                            "-m",
                            "vision_runs",
                            "compare",
                            str(ds_path),
                            str(base_path),
                            str(cand_path),
                            *extra,
                        ]
                    )
                    self.assertEqual(cmp_cli.returncode, 0, cmp_cli.stderr)
                    self.assertEqual(
                        json.loads(cmp_cli.stdout),
                        compare(dataset, baseline, candidate, threshold=threshold),
                    )

            mismatch = _run_python(
                [
                    "-m",
                    "vision_runs",
                    "replay",
                    str(out / "detect.dataset.json"),
                    str(out / "obb.baseline.run.json"),
                ]
            )
            self.assertNotEqual(mismatch.returncode, 0)

    def test_invalid_threshold_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_dir = Path(tmp) / "should_not_exist"
            res = _run_python(
                [str(EXAMPLE_SCRIPT), str(missing_dir), "--threshold", "1.5"]
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertFalse(missing_dir.exists())

    def test_readme_documents_commands(self):
        self.assertTrue(EXAMPLE_README.is_file())
        content = EXAMPLE_README.read_text(encoding="utf-8")
        for expected in (
            "synthetic_replay.py",
            "vision_runs replay",
            "vision_runs compare",
            *EXPECTED_FILES,
        ):
            self.assertIn(expected, content)
