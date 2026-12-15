import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from dataset_generator_m1.annotation_evidence import encode_mask_evidence
from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.cli import main
from dataset_generator_m1.config import load_profile
from dataset_generator_m1.exporter import ExportOptions, export_pools
from dataset_generator_m1.families import family_names
from dataset_generator_m1.generator import GenerationOptions, generate_pool
from dataset_generator_m1.inspection import inspect_pool
from dataset_generator_m1.renderer_version import RENDERER_SEMANTICS
from dataset_generator_m1.workflows import compare_artifacts
from helpers import write_derived_composer


def _write_historical_one_class_pad_pool(root: Path, *, schema_version: int = 2) -> None:
    (root / "images").mkdir(parents=True)
    (root / "qa").mkdir()
    Image.new("RGB", (96, 96), "gray").save(root / "images" / "hist_000000.png")
    family_doc = {
        "schema_version": 1,
        "name": "landing-pad",
        "classes": ["pad"],
        "class_mapping": [{"pattern": ".+", "class_template": "pad"}],
        "rotation": {"mode": "square", "angle_degrees": [-180.0, 180.0], "probability": 1.0},
        "annotation": {"alpha_threshold": 8, "default_mask_semantics": "visible"},
    }
    run_doc = {
        "schema_version": schema_version,
        "run_id": "landing-pad-hist-0001",
        "renderer_semantics": RENDERER_SEMANTICS,
        "contract_hash": "historical-pad-contract",
        "catalog_fingerprint": "historical-pad-catalog",
        "family": family_doc,
        "profile": {"run": {"num_images": 1}, "output": {"image_size": [96, 96]}},
    }
    if schema_version == 2:
        run_doc["capabilities"] = {
            "detection_boxes": True,
            "full_instance_coverage": True,
            "visible_instance_coverage": True,
        }
        run_doc["annotation_policy"] = family_doc["annotation"]
    (root / "run.json").write_text(json.dumps(run_doc), encoding="utf-8")
    sample = {
        "schema_version": schema_version,
        "sample_id": "hist_000000",
        "slot": 0,
        "geometry_signature": "historical-pad-geometry",
        "intentional_negative": False,
        "attempted_instances": 1,
        "retained_instances": 1,
        "image_path": "images/hist_000000.png",
        "background": {
            "recipe_id": "direct",
            "sources": [{"logical_path": "root0/bg.jpg", "content_hash": hashlib.sha256(b"bg").hexdigest()}],
        },
        "annotations": [
            {
                "instance_id": "instance-000",
                "class_id": 0,
                "class_name": "pad",
                "source_asset": "root0/landing-base.png",
                "source_content_hash": hashlib.sha256(b"hist-pad").hexdigest(),
                "bbox": [16, 16, 48, 48],
                "normalized_bbox": [32 / 96, 32 / 96, 32 / 96, 32 / 96],
                "visible_bbox_fraction": 1.0,
                "visible_support_fraction": 1.0,
            }
        ],
    }
    if schema_version == 2:
        mask = np.zeros((96, 96), dtype=np.uint8)
        mask[16:48, 16:48] = 255
        encoded = encode_mask_evidence((mask,), (mask,), ("instance-000",), image_size=(96, 96), alpha_threshold=8)
        (root / "masks").mkdir()
        (root / "masks" / "hist_000000.npz").write_bytes(encoded.archive_bytes)
        sample["mask_evidence"] = {**encoded.manifest, "path": "masks/hist_000000.npz"}
    (root / "samples.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
    (root / "summary.json").write_text(
        json.dumps(
            {
                "status": "complete",
                "accepted_samples": 1,
                "contract_hash": run_doc["contract_hash"],
                "class_counts": {"pad": 1},
            }
        ),
        encoding="utf-8",
    )
    (root / "control.json").write_text(json.dumps({"actual_state": "complete"}), encoding="utf-8")
    for name in ("rejections.jsonl", "metrics.jsonl", "control-events.jsonl"):
        (root / name).write_text("", encoding="utf-8")
    (root / "qa" / "index.html").write_text("<html></html>", encoding="utf-8")


def test_pad_task_uses_shared_generation_masks_and_both_exports(tmp_path: Path):
    assert "landing-pad" in family_names()
    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 4, "max_candidate_attempts": 5},
        "output": {"image_size": [160, 120], "image_format": "png"},
        "sampling": {"instances_per_image": [2, 2], "foreground_size": [0.12, 0.12], "count_policy": "require-count"},
        "reporting": {"qa_samples": 1},
        "background_mixing": {"recipe_weights": {"direct": 1.0}},
    })
    resolved = load_profile(config)
    assert resolved.family.classes == ("landing_base", "takeoff_base")
    catalog = build_asset_catalog(resolved)
    expected_by_asset = {
        asset.logical_path: (asset.class_id, asset.class_name, asset.content_hash)
        for asset in catalog.foregrounds
    }
    assert expected_by_asset == {
        "root0/landing-base.png": (
            0,
            "landing_base",
            "cd0b624318f6a488c2cbf2a2a7648865ea10c5c0b590a190ebe487711e1a6058",
        ),
        "root0/takeoff-base.png": (
            1,
            "takeoff_base",
            "24eeb469a790b60976aa560b9d706d7a4bc143e5e114dfd0872370be6c8a7b89",
        ),
    }

    records = []
    for workers in (1, 2):
        pool = tmp_path / f"pool-{workers}"
        result = generate_pool(resolved, pool, GenerationOptions(display="quiet", workers=workers))
        assert result["status"] == "complete"
        assert inspect_pool(pool)["status"] == "valid"
        manifest = json.loads((pool / "run.json").read_text(encoding="utf-8"))
        assert manifest["family"]["classes"] == ["landing_base", "takeoff_base"]
        samples = [json.loads(line) for line in (pool / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
        assert all(len(sample["annotations"]) == 2 for sample in samples)
        seen_classes = set()
        for sample in samples:
            for annotation in sample["annotations"]:
                assert (
                    annotation["class_id"],
                    annotation["class_name"],
                    annotation["source_content_hash"],
                ) == expected_by_asset[annotation["source_asset"]]
                seen_classes.add(annotation["class_name"])
        assert seen_classes == {"landing_base", "takeoff_base"}
        sample_by_id = {sample["sample_id"]: sample for sample in samples}
        records.append([(s["geometry_signature"], s["annotations"], s["mask_evidence"]["sha256"]) for s in samples])
        for task in ("detection", "segmentation"):
            export_dir = tmp_path / f"{task}-{workers}"
            export = export_pools([pool], export_dir, ExportOptions(task=task, splits={"train": 1.0}))
            assert export["status"] in {"complete", "complete_with_warnings"}
            assert export["classes"] == ["landing_base", "takeoff_base"]
            data_yaml = yaml.safe_load((export_dir / "data.yaml").read_text(encoding="utf-8"))
            assert data_yaml["names"] == {0: "landing_base", 1: "takeoff_base"}
            exported_class_ids = set()
            for item in export["samples"]:
                label_path = export_dir / "labels" / item["split"] / f"{Path(item['filename']).stem}.txt"
                label_ids = [int(line.split()[0]) for line in label_path.read_text(encoding="utf-8").splitlines() if line.strip()]
                assert label_ids == [ann["class_id"] for ann in sample_by_id[item["sample_id"]]["annotations"]]
                exported_class_ids.update(label_ids)
            assert exported_class_ids == {0, 1}
    assert records[0] == records[1]


@pytest.mark.parametrize("policy", ["best-effort", "require-count"])
def test_count_policy_never_falls_back_silently(tmp_path: Path, policy: str):
    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 1, "max_candidate_attempts": 2},
        "output": {"image_size": [96, 96], "image_format": "png"},
        "sampling": {"instances_per_image": [20, 20], "foreground_size": [0.8, 0.8], "placement_attempts": 3, "count_policy": policy},
        "background_mixing": {"recipe_weights": {"direct": 1.0}},
    })
    summary = generate_pool(load_profile(config), tmp_path / "pool", GenerationOptions(display="quiet"))
    if policy == "require-count":
        assert summary["accepted_samples"] == 0
        assert summary["status"] == "failed"
    else:
        assert summary["accepted_samples"] <= 1
    assert summary["object_rejections"] > 0


def test_pad_class_mapping_supports_class_subdirectories_and_rejects_unrecognized_or_missing(tmp_path: Path):
    subdir_root = tmp_path / "subdir_fg"
    for folder, size in (("landing_base", (64, 64)), ("landing-base", (72, 72)), ("takeoff_base", (96, 72)), ("takeoff-base", (80, 60))):
        (subdir_root / folder).mkdir(parents=True)
        Image.new("RGBA", size, (37, 64, 143, 255)).save(subdir_root / folder / "variant.png")

    config = write_derived_composer(tmp_path, "landing-pad", {
        "assets": {
            "backgrounds": {"paths": [str(Path("backgrounds").resolve())], "recursive": True},
            "foregrounds": {"paths": [str(subdir_root)], "recursive": True},
        },
    })
    catalog = build_asset_catalog(load_profile(config))
    assert catalog.quality.class_counts == {"landing_base": 2, "takeoff_base": 2}
    assert {(item.group, item.class_id, item.class_name) for item in catalog.foregrounds} == {
        ("landing_base", 0, "landing_base"),
        ("landing-base", 0, "landing_base"),
        ("takeoff_base", 1, "takeoff_base"),
        ("takeoff-base", 1, "takeoff_base"),
    }

    unknown_root = tmp_path / "unknown_fg"
    unknown_root.mkdir()
    Image.new("RGBA", (32, 32), (255, 255, 0, 255)).save(unknown_root / "pad.png")
    unknown_cfg = write_derived_composer(tmp_path / "unknown", "landing-pad", {
        "assets": {
            "backgrounds": {"paths": [str(Path("backgrounds").resolve())], "recursive": True},
            "foregrounds": {"paths": [str(unknown_root)], "recursive": True},
        },
    })
    with pytest.raises(ValueError, match="must match exactly one class rule"):
        build_asset_catalog(load_profile(unknown_cfg))

    incomplete_root = tmp_path / "incomplete_fg"
    incomplete_root.mkdir()
    Image.new("RGBA", (32, 32), (255, 255, 0, 255)).save(incomplete_root / "landing-base.png")
    incomplete_cfg = write_derived_composer(tmp_path / "incomplete", "landing-pad", {
        "assets": {
            "backgrounds": {"paths": [str(Path("backgrounds").resolve())], "recursive": True},
            "foregrounds": {"paths": [str(incomplete_root)], "recursive": True},
        },
    })
    with pytest.raises(ValueError, match="Declared classes without assets"):
        build_asset_catalog(load_profile(incomplete_cfg))


def test_historical_one_class_pad_pool_reads_exports_and_refuses_resume_or_mixing(tmp_path: Path):
    old_v2 = tmp_path / "old-v2"
    old_v1 = tmp_path / "old-v1"
    _write_historical_one_class_pad_pool(old_v2, schema_version=2)
    _write_historical_one_class_pad_pool(old_v1, schema_version=1)

    assert inspect_pool(old_v2)["status"] == "valid"
    assert inspect_pool(old_v1)["status"] == "valid"

    for task in ("detection", "segmentation"):
        out = tmp_path / f"export-v2-{task}"
        summary = export_pools([old_v2], out, ExportOptions(task=task, splits={"train": 1.0}))
        assert summary["classes"] == ["pad"]
        assert yaml.safe_load((out / "data.yaml").read_text(encoding="utf-8"))["names"] == {0: "pad"}
        label = next((out / "labels").rglob("*.txt")).read_text(encoding="utf-8")
        assert label.startswith("0 ")

    v1_det = export_pools([old_v1], tmp_path / "export-v1-det", ExportOptions(task="detection", splits={"train": 1.0}))
    assert v1_det["classes"] == ["pad"]
    with pytest.raises(ValueError, match="pool schema v2"):
        export_pools([old_v1], tmp_path / "export-v1-seg", ExportOptions(task="segmentation", splits={"train": 1.0}))

    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 1, "max_candidate_attempts": 5},
        "output": {"image_size": [96, 96], "image_format": "png"},
        "sampling": {"instances_per_image": [1, 1], "foreground_size": [0.2, 0.2]},
        "reporting": {"qa_samples": 0},
        "background_mixing": {"recipe_weights": {"direct": 1.0}},
    })
    resolved = load_profile(config)
    new_pool = tmp_path / "new-v2"
    assert generate_pool(resolved, new_pool, GenerationOptions(display="quiet"))["status"] == "complete"

    comparison = compare_artifacts(old_v2 / "summary.json", new_pool / "summary.json", tmp_path / "comparison")
    assert comparison["status"] == "complete"
    assert "pad" in comparison["class_distribution_changes"]

    before_samples = (old_v2 / "samples.jsonl").read_bytes()
    with pytest.raises(ValueError, match="class catalog changed"):
        generate_pool(resolved, old_v2, GenerationOptions(display="quiet", resume=True))
    assert (old_v2 / "samples.jsonl").read_bytes() == before_samples

    mixed_out = tmp_path / "mixed-export"
    with pytest.raises(ValueError, match="Cannot mix historical one-class"):
        export_pools([old_v2, new_pool], mixed_out, ExportOptions(splits={"train": 1.0}))
    assert not mixed_out.exists()


def test_inspection_detects_invalid_or_mismatched_annotation_classes(tmp_path: Path):
    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 1, "max_candidate_attempts": 5},
        "output": {"image_size": [96, 96], "image_format": "png"},
        "sampling": {"instances_per_image": [1, 1], "foreground_size": [0.2, 0.2]},
        "reporting": {"qa_samples": 0},
        "background_mixing": {"recipe_weights": {"direct": 1.0}},
    })
    pool = tmp_path / "pool"
    assert generate_pool(load_profile(config), pool, GenerationOptions(display="quiet"))["status"] == "complete"
    samples_path = pool / "samples.jsonl"
    original = samples_path.read_text(encoding="utf-8")

    bad_name = json.loads(original)
    bad_name["annotations"][0]["class_name"] = "pad"
    samples_path.write_text(json.dumps(bad_name) + "\n", encoding="utf-8")
    invalid_name = inspect_pool(pool)
    assert invalid_name["status"] == "invalid"
    assert any(item["code"] == "ANNOTATION_CLASS_INVALID" for item in invalid_name["findings"])

    bad_id = json.loads(original)
    bad_id["annotations"][0]["class_id"] = (bad_id["annotations"][0]["class_id"] + 1) % 2
    samples_path.write_text(json.dumps(bad_id) + "\n", encoding="utf-8")
    invalid_id = inspect_pool(pool)
    assert invalid_id["status"] == "invalid"
    assert any(item["code"] == "ANNOTATION_CLASS_ID_MISMATCH" for item in invalid_id["findings"])


def test_cli_validate_exposes_two_class_landing_pad_catalog(capsys):
    exit_code = main(
        [
            "validate",
            "--config",
            "examples/configs/landing-pad_minimal.yaml",
            "--display",
            "quiet",
            "--output-format",
            "json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["status"] == "valid"
    assert payload["family"] == "landing-pad"
    assert payload["catalog"]["classes"] == ["landing_base", "takeoff_base"]
    assert payload["catalog"]["class_counts"] == {"landing_base": 1, "takeoff_base": 1}
