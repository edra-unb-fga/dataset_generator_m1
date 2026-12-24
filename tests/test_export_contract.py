import json
import hashlib
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from dataset_generator_m1.annotation_evidence import encode_mask_evidence
from dataset_generator_m1.exporter import ExportOptions, export_pools, parse_splits
from dataset_generator_m1.split_planning import plan_asset_disjoint_splits


def _content_hashed(samples):
    for sample in samples:
        for source in sample.get("annotations", []):
            if "source_content_hash" in source:
                source["source_content_hash"] = hashlib.sha256(source["source_content_hash"].encode()).hexdigest()
        for source in sample.get("background", {}).get("sources", []):
            if "content_hash" in source:
                source["content_hash"] = hashlib.sha256(source["content_hash"].encode()).hexdigest()
    return samples


def make_pool(
    root: Path,
    class_name: str,
    *,
    background: str,
    schema_version: int = 1,
    family_name: str | None = None,
    family_classes: list[str] | None = None,
) -> None:
    (root / "images").mkdir(parents=True)
    (root / "qa").mkdir()
    Image.new("RGB", (8, 8), "gray").save(root / "images" / "same.png")
    family_doc: dict[str, object] = {"classes": family_classes or [class_name]}
    if family_name is not None:
        family_doc["name"] = family_name
    run = {
        "schema_version": schema_version,
        "run_id": f"run-{class_name}",
        "contract_hash": f"contract-{class_name}",
        "catalog_fingerprint": f"catalog-{class_name}",
        "family": family_doc,
        "profile": {"run": {"num_images": 1}, "output": {"image_size": [8, 8]}},
    }
    if schema_version == 2:
        run["capabilities"] = {"detection_boxes": True, "full_instance_coverage": True, "visible_instance_coverage": True}
        run["annotation_policy"] = {"alpha_threshold": 8, "default_mask_semantics": "visible"}
    (root / "run.json").write_text(json.dumps(run), encoding="utf-8")
    sample = {
        "sample_id": "duplicate-id",
        "image_path": "images/same.png",
        "background": {"sources": [{"logical_path": background, "content_hash": hashlib.sha256(background.encode()).hexdigest()}]},
        "annotations": [
            {
                "class_name": class_name,
                "source_asset": "root0/shared-foreground.png",
                "source_content_hash": hashlib.sha256(b"shared-foreground-content").hexdigest(),
                "bbox": [2, 2, 6, 6],
                "normalized_bbox": [0.5, 0.5, 0.5, 0.5],
            }
        ],
    }
    if schema_version == 2:
        sample["annotations"][0]["instance_id"] = "instance-000"
        mask = np.zeros((8, 8), dtype=np.uint8)
        mask[2:6, 2:6] = 255
        encoded = encode_mask_evidence((mask,), (mask,), ("instance-000",), image_size=(8, 8), alpha_threshold=8)
        (root / "masks").mkdir()
        (root / "masks" / "same.npz").write_bytes(encoded.archive_bytes)
        sample["mask_evidence"] = {**encoded.manifest, "path": "masks/same.npz"}
    (root / "samples.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
    (root / "summary.json").write_text(json.dumps({"status": "complete", "accepted_samples": 1, "contract_hash": run["contract_hash"]}), encoding="utf-8")
    (root / "control.json").write_text(json.dumps({"actual_state": "complete"}), encoding="utf-8")
    for name in ("rejections.jsonl", "metrics.jsonl", "control-events.jsonl"):
        (root / name).write_text("", encoding="utf-8")
    (root / "qa" / "index.html").write_text("<html></html>", encoding="utf-8")


def test_export_handles_pool_identity_collisions_and_remaps_classes(tmp_path: Path) -> None:
    left, right = tmp_path / "left", tmp_path / "right"
    make_pool(left, "class-a", background="root0/a.png")
    make_pool(right, "class-b", background="root0/b.png")

    summary = export_pools(
        [left, right],
        tmp_path / "export",
        ExportOptions(
            strategy="asset-disjoint", splits={"train": 0.5, "val": 0.5}, preserve_names=True, allow_empty_splits=True
        ),
    )

    assert len(summary["samples"]) == 2
    assert len({sample["filename"] for sample in summary["samples"]}) == 2
    assert len({sample["split"] for sample in summary["samples"]}) == 1
    assert summary["classes"] == ["class-a", "class-b"]
    labels = sorted((tmp_path / "export" / "labels").rglob("*.txt"))
    assert {label.read_text(encoding="utf-8").split()[0] for label in labels} == {"0", "1"}
    serialized = (tmp_path / "export" / "export.json").read_text(encoding="utf-8")
    assert str(left.resolve()) not in serialized and str(right.resolve()) not in serialized


@pytest.mark.parametrize("strategy", ["random", "stratified", "asset-disjoint"])
def test_segmentation_export_uses_mask_evidence_and_records_fidelity(tmp_path: Path, strategy: str) -> None:
    pool = tmp_path / "pool"
    make_pool(pool, "class-a", background="root0/a.png", schema_version=2)

    summary = export_pools(
        [pool],
        tmp_path / "segmentation",
        ExportOptions(task="segmentation", mask_semantics="family", strategy=strategy, splits={"train": 1.0}),
    )

    label = next((tmp_path / "segmentation" / "labels").rglob("*.txt")).read_text(encoding="utf-8").split()
    assert label[0] == "0"
    assert len(label) >= 7
    assert summary["task"] == "segmentation"
    assert summary["mask_semantics"] == "visible"
    assert summary["status"] == "complete"
    assert summary["fidelity"]["instances"] == 1
    assert summary["source_pools"][0]["run_id"] == "run-class-a"


def test_segmentation_export_rejects_v1_before_creating_output(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    output = tmp_path / "segmentation"
    make_pool(pool, "class-a", background="root0/a.png", schema_version=1)

    with pytest.raises(ValueError, match="pool schema v2"):
        export_pools([pool], output, ExportOptions(task="segmentation"))
    assert not output.exists()


def test_full_and_visible_segmentation_semantics_are_independently_exportable(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    make_pool(pool, "class-a", background="root0/a.png", schema_version=2)
    full = np.zeros((8, 8), dtype=np.uint8)
    visible = np.zeros_like(full)
    full[1:7, 1:7] = 255
    visible[2:6, 2:6] = 255
    encoded = encode_mask_evidence((full,), (visible,), ("instance-000",), image_size=(8, 8), alpha_threshold=8)
    (pool / "masks" / "same.npz").write_bytes(encoded.archive_bytes)
    sample = json.loads((pool / "samples.jsonl").read_text(encoding="utf-8"))
    sample["mask_evidence"] = {**encoded.manifest, "path": "masks/same.npz"}
    (pool / "samples.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")

    visible_summary = export_pools(
        [pool], tmp_path / "visible", ExportOptions(task="segmentation", mask_semantics="visible", splits={"train": 1.0})
    )
    full_summary = export_pools(
        [pool], tmp_path / "full", ExportOptions(task="segmentation", mask_semantics="full", splits={"train": 1.0})
    )

    visible_label = next((tmp_path / "visible" / "labels").rglob("*.txt")).read_text(encoding="utf-8")
    full_label = next((tmp_path / "full" / "labels").rglob("*.txt")).read_text(encoding="utf-8")
    assert visible_label != full_label
    assert visible_summary["mask_semantics"] == "visible"
    assert full_summary["mask_semantics"] == "full"


def test_lossy_topology_completes_export_with_actionable_warnings(tmp_path: Path) -> None:
    pool = tmp_path / "pool"
    make_pool(pool, "class-a", background="root0/a.png", schema_version=2)
    mask = np.zeros((8, 8), dtype=np.uint8)
    mask[1:7, 1:7] = 255
    mask[3:5, 3:5] = 0
    encoded = encode_mask_evidence((mask,), (mask,), ("instance-000",), image_size=(8, 8), alpha_threshold=8)
    (pool / "masks" / "same.npz").write_bytes(encoded.archive_bytes)
    sample = json.loads((pool / "samples.jsonl").read_text(encoding="utf-8"))
    sample["annotations"][0]["bbox"] = [1, 1, 7, 7]
    sample["annotations"][0]["normalized_bbox"] = [0.5, 0.5, 0.75, 0.75]
    sample["mask_evidence"] = {**encoded.manifest, "path": "masks/same.npz"}
    (pool / "samples.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")

    summary = export_pools(
        [pool], tmp_path / "segmentation", ExportOptions(task="segmentation", splits={"train": 1.0})
    )

    assert summary["status"] == "complete_with_warnings"
    assert summary["fidelity"]["warning_instances"] == 1
    codes = {item["code"] for item in summary["fidelity"]["findings"][0]["warnings"]}
    assert "MASK_HOLES_FILLED" in codes


def test_asset_disjoint_analysis_explains_impossible_and_fragile_splits() -> None:
    samples = [
        {"_key": "a", "annotations": [{"class_name": "dial", "source_asset": "fg/shared.png", "source_content_hash": "shared"}], "background": {"sources": [{"content_hash": "a"}]}},
        {"_key": "b", "annotations": [{"class_name": "dial", "source_asset": "fg/shared.png", "source_content_hash": "shared"}], "background": {"sources": [{"content_hash": "b"}]}},
        {"_key": "c", "annotations": [], "background": {"sources": [{"content_hash": "c"}]}},
    ]

    samples = _content_hashed(samples)
    plan = plan_asset_disjoint_splits(samples, {"train": 0.5, "val": 0.25, "test": 0.25}, seed=7)

    assert plan["analysis"]["component_count"] == 2
    assert plan["analysis"]["component_sizes"] == [2, 1]
    assert plan["analysis"]["classes"]["dial"]["component_support"] == 1
    assert plan["analysis"]["negative_samples"] == 1
    assert plan["analysis"]["feasibility"]["all_splits_populatable"] is False
    assert plan["analysis"]["feasibility"]["fragile_classes"] == ["dial"]
    assert "ASSET_DISJOINT_SPLITS_IMPOSSIBLE" in {item["code"] for item in plan["analysis"]["warnings"]}
    assert "CLASS_PARTITION_FRAGILE" in {item["code"] for item in plan["analysis"]["warnings"]}
    assert set(plan["comparisons"]) == {"hash", "greedy-sample", "greedy-class"}
    assert plan["selected_policy"] == "hash"
    reversed_plan = plan_asset_disjoint_splits(list(reversed(samples)), {"train": 0.5, "val": 0.25, "test": 0.25}, seed=7)
    assert reversed_plan["analysis"] == plan["analysis"]
    assert reversed_plan["comparisons"] == plan["comparisons"]
    assert reversed_plan["assignments"] == plan["assignments"]


def test_analyze_only_writes_no_export_tree_and_matches_embedded_analysis(tmp_path: Path) -> None:
    left, right = tmp_path / "left", tmp_path / "right"
    make_pool(left, "class-a", background="root0/a.png")
    make_pool(right, "class-b", background="root0/b.png")
    output = tmp_path / "unused-export"
    options = ExportOptions(
        strategy="asset-disjoint",
        splits={"train": 0.5, "val": 0.5},
        analyze_only=True,
    )

    analysis = export_pools([left, right], None, options)
    exported = export_pools(
        [left, right],
        tmp_path / "actual-export",
        ExportOptions(strategy="asset-disjoint", splits={"train": 0.5, "val": 0.5}, allow_empty_splits=True),
    )

    assert analysis["mode"] == "analyze-only"
    assert not output.exists()
    assert analysis["split_analysis"] == exported["split_analysis"]
    assert exported["status"] == "complete_with_warnings"
    assert str(left.resolve()) not in json.dumps(analysis)


def test_asset_disjoint_uses_content_identity_and_rejects_legacy_missing_hashes() -> None:
    duplicate = "same-bytes"
    samples = [
        {"_key": "renamed-a", "annotations": [{"class_name": "dial", "source_asset": "one.png", "source_content_hash": duplicate}], "background": {"sources": [{"logical_path": "a.jpg", "content_hash": "background-a"}]}},
        {"_key": "renamed-b", "annotations": [{"class_name": "dial", "source_asset": "copied.png", "source_content_hash": duplicate}], "background": {"sources": [{"logical_path": "b.jpg", "content_hash": "background-b"}]}},
    ]
    samples = _content_hashed(samples)
    plan = plan_asset_disjoint_splits(samples, {"train": 0.5, "test": 0.5}, seed=2)
    assert plan["analysis"]["component_count"] == 1

    with pytest.raises(ValueError, match="content hashes"):
        plan_asset_disjoint_splits(
            [{"_key": "legacy", "annotations": [{"class_name": "dial", "source_asset": "old.png"}], "background": {"sources": []}}],
            {"train": 1.0},
            seed=2,
        )


def test_greedy_sample_comparison_optimizes_global_requested_distribution() -> None:
    samples = [
        {"_key": str(index), "annotations": [{"class_name": "dial", "source_content_hash": f"foreground-{index}"}], "background": {"sources": [{"content_hash": f"background-{index}"}]}}
        for index in range(100)
    ]

    samples = _content_hashed(samples)
    plan = plan_asset_disjoint_splits(samples, {"train": 0.8, "val": 0.1, "test": 0.1}, seed=7)

    assert plan["comparisons"]["greedy-sample"]["sample_counts"] == {"train": 80, "val": 10, "test": 10}


@pytest.mark.parametrize("task", ["detection", "segmentation"])
def test_two_class_landing_pad_export_preserves_declared_class_ids_when_single_class_sampled(
    tmp_path: Path, task: str
) -> None:
    pool = tmp_path / "pool"
    make_pool(
        pool,
        "takeoff_base",
        background="root0/a.png",
        schema_version=2,
        family_name="landing-pad",
        family_classes=["landing_base", "takeoff_base"],
    )

    out = tmp_path / f"export-{task}"
    summary = export_pools([pool], out, ExportOptions(task=task, splits={"train": 1.0}))

    assert summary["classes"] == ["landing_base", "takeoff_base"]
    assert yaml.safe_load((out / "data.yaml").read_text(encoding="utf-8"))["names"] == {
        0: "landing_base",
        1: "takeoff_base",
    }
    label = next((out / "labels").rglob("*.txt")).read_text(encoding="utf-8")
    assert label.startswith("1 ")


def test_historical_one_class_pad_pool_exports_separately_and_refuses_mixed_export(tmp_path: Path) -> None:
    old_pad, new_pad = tmp_path / "old-pad", tmp_path / "new-pad"
    make_pool(old_pad, "pad", background="root0/a.png", schema_version=2, family_name="landing-pad", family_classes=["pad"])
    make_pool(
        new_pad,
        "landing_base",
        background="root0/b.png",
        schema_version=2,
        family_name="landing-pad",
        family_classes=["landing_base", "takeoff_base"],
    )

    old_out = tmp_path / "old-export"
    old_summary = export_pools([old_pad], old_out, ExportOptions(splits={"train": 1.0}))
    assert old_summary["classes"] == ["pad"]
    assert next((old_out / "labels").rglob("*.txt")).read_text(encoding="utf-8").startswith("0 ")

    mixed_out = tmp_path / "mixed-export"
    with pytest.raises(ValueError, match="Cannot mix historical one-class"):
        export_pools([old_pad, new_pad], mixed_out, ExportOptions(splits={"train": 1.0}))
    assert not mixed_out.exists()

    with pytest.raises(ValueError, match="Cannot mix historical one-class"):
        export_pools([old_pad, new_pad], None, ExportOptions(strategy="asset-disjoint", analyze_only=True))


@pytest.mark.parametrize("strategy", ["random", "stratified", "asset-disjoint"])
def test_export_refuses_an_empty_split_unless_allowed(tmp_path: Path, strategy: str) -> None:
    pool, output = tmp_path / "pool", tmp_path / "export"
    make_pool(pool, "class-a", background="root0/a.png")
    splits = {"train": 0.8, "val": 0.1, "test": 0.1}

    with pytest.raises(ValueError, match="Empty split: .*--allow-empty-splits"):
        export_pools([pool], output, ExportOptions(strategy=strategy, splits=splits))
    assert not output.exists()

    summary = export_pools([pool], output, ExportOptions(strategy=strategy, splits=splits, allow_empty_splits=True))
    filled = [name for name, count in summary["split_counts"].items() if count]
    data = yaml.safe_load((output / "data.yaml").read_text(encoding="utf-8"))
    assert {name for name in data if name not in {"path", "names"}} == set(filled)
    assert all((output / data[name]).is_dir() for name in filled)


def test_split_names_cannot_replace_yolo_keys() -> None:
    with pytest.raises(ValueError, match="reserved"):
        parse_splits("train=0.9,names=0.1")
