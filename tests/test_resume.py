import hashlib
import json
from pathlib import Path

import pytest

from dataset_generator_m1.config import load_profile
from dataset_generator_m1.generator import GenerationOptions, generate_pool
from dataset_generator_m1.inspection import inspect_pool
from helpers import write_derived_composer


def composer(root: Path, *, images: int = 3, label: str = "resume", seed: int = 5, qa: int = 1):
    root.mkdir(parents=True, exist_ok=True)
    return load_profile(
        write_derived_composer(
            root,
            "landing-pad",
            {
                "run": {"num_images": images, "label": label, "seed": seed, "max_candidate_attempts": 5},
                "output": {"image_size": [96, 96], "image_format": "png"},
                "background_mixing": {"recipe_weights": {"direct": 1.0}},
                "reporting": {"qa_samples": qa},
            },
        )
    )


def run(resolved, pool: Path, *, workers: int = 1, resume: bool = False):
    return generate_pool(resolved, pool, GenerationOptions(display="quiet", workers=workers, resume=resume))


def files(pool: Path) -> dict[str, str]:
    return {
        path.relative_to(pool).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in ("images", "masks")
        for path in (pool / folder).iterdir()
    }


def test_pool_grows_with_other_workers_qa_and_checkout_and_matches_a_fresh_run(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    small = composer(tmp_path / "first")
    run(small, pool)
    before = files(pool)

    # Another folder and label give another contract hash, but the same scenes.
    larger = composer(tmp_path / "second", images=5, label="renamed", qa=4)
    assert larger.contract_hash != small.contract_hash
    summary = run(larger, pool, workers=2, resume=True)

    assert summary["status"] == "complete" and summary["accepted_samples"] == 5
    assert summary["resume"] == {"previous_target": 3, "target": 5, "software_changes": {}, "damaged_slots": []}
    manifest = json.loads((pool / "run.json").read_text(encoding="utf-8"))
    assert manifest["growth"] == [{"from": 3, "to": 5}]
    assert manifest["contract_hash"] == small.contract_hash
    grown = files(pool)
    assert before.items() <= grown.items()
    assert all(Path(name).name.startswith("resume_") for name in grown)
    assert inspect_pool(pool)["findings"] == []

    fresh = tmp_path / "fresh"
    run(composer(tmp_path / "third", images=5), fresh)
    assert sorted(files(fresh).values()) == sorted(grown.values())
    # The grown pool can resume again, including with its original settings file path.
    assert run(larger, pool, resume=True)["status"] == "complete"


@pytest.mark.parametrize("damage", ["missing-image", "truncated-image", "missing-mask", "changed-mask"])
def test_resume_recreates_lost_or_damaged_files_exactly(tmp_path: Path, damage: str) -> None:
    pool = tmp_path / "pool"
    resolved = composer(tmp_path / "config")
    run(resolved, pool)
    original = files(pool)
    victim = sorted((pool / ("images" if "image" in damage else "masks")).iterdir())[1]
    if damage.startswith("missing"):
        victim.unlink()
    elif damage == "truncated-image":
        victim.write_bytes(victim.read_bytes()[:200])
    else:
        victim.write_bytes(victim.read_bytes() + b"x")
    assert inspect_pool(pool)["status"] == "invalid"

    summary = run(resolved, pool, resume=True)

    assert summary["status"] == "complete" and summary["accepted_samples"] == 3
    assert [item["slot"] for item in summary["resume"]["damaged_slots"]] == [1]
    assert files(pool) == original
    assert inspect_pool(pool)["findings"] == []


def test_resume_recovers_when_every_image_is_lost(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    resolved = composer(tmp_path / "config")
    run(resolved, pool)
    original = files(pool)
    for path in (pool / "images").iterdir():
        path.unlink()
    assert run(resolved, pool, resume=True)["accepted_samples"] == 3
    assert files(pool) == original


def test_resume_refuses_changed_scenes_and_smaller_targets_without_touching_the_pool(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    run(composer(tmp_path / "config"), pool)
    before = {path: path.read_bytes() for path in (pool / "run.json", pool / "samples.jsonl")}
    with pytest.raises(ValueError, match="generation identity changed"):
        run(composer(tmp_path / "other-seed", images=5, seed=6), pool, resume=True)
    with pytest.raises(ValueError, match="can only grow"):
        run(composer(tmp_path / "smaller", images=2), pool, resume=True)
    assert all(path.read_bytes() == content for path, content in before.items())
