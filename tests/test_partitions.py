import json
from pathlib import Path

from PIL import Image
import pytest

from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.config import load_profile, load_yaml_strict
from dataset_generator_m1.partitions import plan_source_partitions
from dataset_generator_m1.configurator import save_composer
from dataset_generator_m1.generator import generate_pool, GenerationOptions
from dataset_generator_m1.exporter import export_pools, ExportOptions
from dataset_generator_m1.split_planning import plan_asset_disjoint_splits
from helpers import write_derived_composer


def test_background_partitions_are_portable_and_consumed_before_generation(tmp_path: Path):
    resolved = load_profile("examples/configs/landing-pad_minimal.yaml")
    catalog = build_asset_catalog(resolved)
    manifest = plan_source_partitions(catalog, {"train": 0.5, "val": 0.5}, 42, "background-disjoint")
    assert manifest["feasible"] is True
    assert set(manifest["shared_foreground_identities"]) == {a.content_hash for a in catalog.foregrounds}
    assert len(manifest["shared_foreground_identities"]) == 2
    assert manifest == plan_source_partitions(catalog, {"train": 0.5, "val": 0.5}, 42, "background-disjoint")
    path = tmp_path / "partition.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    pools = []
    hashes = []
    for split in manifest["splits"]:
        doc = load_yaml_strict("examples/configs/landing-pad_minimal.yaml")
        doc["inline"] = {"assets": {**resolved.profile.assets.model_dump(mode="json"), "partition": {"manifest_file": str(path), "split": split}},
                         "run": {"num_images": 1}, "output": {"image_size": [96, 96]}, "reporting": {"qa_samples": 0},
                         "background_mixing": {"recipe_weights": {"direct": 1.0}}}
        config = save_composer(doc, tmp_path / f"{split}.yaml")
        current = load_profile(config)
        hashes.append({a.content_hash for a in build_asset_catalog(current).backgrounds})
        pool = tmp_path / split
        assert generate_pool(current, pool, GenerationOptions(display="quiet"))["status"] == "complete"
        pools.append(pool)
    assert not hashes[0] & hashes[1]
    for task in ("detection", "segmentation"):
        result = export_pools(pools, tmp_path / task, ExportOptions(task=task, strategy="background-disjoint", splits=manifest["splits"]))
        assert {row["split"] for row in result["samples"]} == {"train", "val"}
        assert result["classes"] == ["landing_base", "takeoff_base"]
        assert result["split_analysis"]["analysis"]["pre_generation"] is True
    samples = [json.loads((pool / "samples.jsonl").read_text()) for pool in pools]
    for strategy in ("random", "stratified"):
        destination = tmp_path / f"invalid-{strategy}"
        with pytest.raises(ValueError, match="Partitioned pools"):
            export_pools(pools, destination, ExportOptions(strategy=strategy))
        assert not destination.exists()
    from dataset_generator_m1.runstore import _sanitized_profile
    assert _sanitized_profile(current)["assets"]["partition"]["manifest_file"] == "partition.json"
    for i, sample in enumerate(samples):
        sample["_key"] = str(i)
    plan = plan_asset_disjoint_splits(samples, manifest["splits"], 42, policy="background-disjoint")
    assert plan["analysis"]["component_count"] == 2


def test_strict_pad_partition_reports_insufficient_independent_artwork():
    catalog = build_asset_catalog(load_profile("examples/configs/landing-pad_minimal.yaml"))
    result = plan_source_partitions(catalog, {"train": .8, "val": .1, "test": .1}, 42, "asset-disjoint")
    assert result["feasible"] is False
    assert any(row["missing_classes"] for row in result["support"].values())


def test_missing_background_lineage_cannot_claim_isolation():
    with pytest.raises(ValueError, match="lineage"):
        plan_asset_disjoint_splits([{"_key": "empty", "annotations": []}], {"train": 1.0}, 42)


def test_copy_partitioned_composer_preserves_manifest_meaning(tmp_path):
    from dataset_generator_m1.configurator import copy_composer
    resolved = load_profile("examples/configs/landing-pad_minimal.yaml")
    manifest = plan_source_partitions(build_asset_catalog(resolved), {"train": 1.0}, 42, "background-disjoint")
    source = tmp_path / "source"
    source.mkdir()
    (source / "partition.json").write_text(json.dumps(manifest))
    doc = load_yaml_strict("examples/configs/landing-pad_minimal.yaml")
    doc["inline"] = {"assets": {**resolved.profile.assets.model_dump(mode="json"), "partition": {"manifest_file": "partition.json", "split": "train"}}}
    original = save_composer(doc, source / "composer.yaml")
    copied = copy_composer(original, tmp_path / "other/composer.yaml")
    assert build_asset_catalog(load_profile(copied)).fingerprint == build_asset_catalog(load_profile(original)).fingerprint


def test_asset_disjoint_pad_partition_is_feasible_with_distinct_designs_per_class(tmp_path: Path):
    fg_root = tmp_path / "pad_foregrounds"
    for class_dir, color_base in (("landing_base", 30), ("takeoff_base", 120)):
        (fg_root / class_dir).mkdir(parents=True)
        for index in range(2):
            Image.new("RGBA", (32, 32), (color_base + index * 20, 80, 140, 255)).save(
                fg_root / class_dir / f"variant_{index}.png"
            )
    config = write_derived_composer(tmp_path, "landing-pad", {
        "assets": {
            "backgrounds": {"paths": [str(Path("backgrounds").resolve())], "recursive": True},
            "foregrounds": {"paths": [str(fg_root)], "recursive": True},
        },
    })
    catalog = build_asset_catalog(load_profile(config))
    manifest = plan_source_partitions(catalog, {"train": 0.5, "val": 0.5}, 42, "asset-disjoint")
    assert manifest["feasible"] is True
    assert all(not row["missing_classes"] for row in manifest["support"].values())
