import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

pytest.importorskip("pycocotools")

from dataset_generator_m1.evaluation import score_dataset, compare_scores
from dataset_generator_m1.evaluation_io import prepare_dataset, encode_mask, instance_mask, validate_coco
from dataset_generator_m1.inspection import _LocalLinks


def fixture_dataset(tmp_path, *, crowd=False):
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (64, 64), "#668844").save(source / "first.png")
    Image.new("RGB", (64, 64), "#777766").save(source / "negative.png")
    mask = np.zeros((64, 64), np.uint8)
    mask[10:30, 10:30] = 1
    mask[15:20, 15:20] = 0
    annotation = {"id": 1, "image_id": 1, "category_id": 0, "bbox": [10, 10, 20, 20],
                  "segmentation": encode_mask(mask), "iscrowd": int(crowd)}
    ground_truth = {"images": [{"id": 1, "file_name": "first.png", "width": 64, "height": 64},
                               {"id": 2, "file_name": "negative.png", "width": 64, "height": 64}],
                    "categories": [{"id": 0, "name": "pad"}, {"id": 1, "name": "unused"}], "annotations": [annotation]}
    (source / "gt.json").write_text(json.dumps(ground_truth))
    manifest = {"schema_version": 1, "format": "coco", "domain": "synthetic", "role": "regression",
                "source": "source", "ground_truth": "gt.json", "annotation_semantics": "visible"}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    result = prepare_dataset(path, tmp_path / "prepared")
    prediction = {k: v for k, v in annotation.items() if k not in {"id", "iscrowd"}}
    prediction["score"] = .9
    return result, prediction


def score(tmp_path, dataset, predictions, name="score", **changes):
    (tmp_path / f"{name}-predictions.json").write_text(json.dumps(predictions))
    manifest = {"schema_version": 1, "dataset_sha256": dataset["dataset_sha256"], "image_ids": [1, 2],
                "predictions": f"{name}-predictions.json", **changes}
    path = tmp_path / f"{name}-manifest.json"
    path.write_text(json.dumps(manifest))
    return score_dataset(tmp_path / "prepared", path, tmp_path / name)


def test_perfect_boxes_and_exact_holey_masks_and_report_links(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    result = score(tmp_path, dataset, [prediction])
    for task in ("bbox", "segm"):
        assert result["tasks"][task]["metrics"]["AP"] == pytest.approx(1)
        assert result["tasks"][task]["per_class"][1]["AP"] is None
        assert result["tasks"][task]["operating_point"]["tp"] == 1
    links = _LocalLinks()
    links.feed((tmp_path / "score/index.html").read_text())
    assert links.values and all((tmp_path / "score" / p).is_file() for p in links.values)


def test_duplicate_and_negative_predictions_are_false_positives(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    result = score(tmp_path, dataset, [prediction, dict(prediction, score=.8), dict(prediction, image_id=2)])
    for task in ("bbox", "segm"):
        point = result["tasks"][task]["operating_point"]
        assert (point["tp"], point["fp"], point["fn"]) == (1, 2, 0)
        assert point["precision"] == pytest.approx(1/3)


def test_empty_and_wrong_class_predictions(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    empty = score(tmp_path, dataset, [], "empty")
    wrong = score(tmp_path, dataset, [dict(prediction, category_id=1)], "wrong")
    assert empty["tasks"]["segm"]["metrics"]["AP"] == 0
    assert empty["tasks"]["bbox"]["operating_point"]["fn"] == 1
    assert wrong["tasks"]["bbox"]["operating_point"]["fp"] == 1


def test_crowd_predictions_are_ignored_and_unsupported_ap_unavailable(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path, crowd=True)
    result = score(tmp_path, dataset, [prediction, dict(prediction, score=.8)])
    for task in ("bbox", "segm"):
        assert result["tasks"][task]["metrics"]["AP"] is None
        assert result["tasks"][task]["operating_point"]["ignored_predictions"] == 2
        assert result["tasks"][task]["operating_point"]["fp"] == 0


@pytest.mark.parametrize("change", [{"image_id": 99}, {"category_id": 99}, {"score": float("nan")},
                                    {"bbox": [-1, 0, 5, 5]}, {"segmentation": {"size": [32, 32], "counts": "bad"}}])
def test_bad_predictions_fail_before_output(tmp_path, change):
    dataset, prediction = fixture_dataset(tmp_path)
    with pytest.raises((ValueError, TypeError)):
        score(tmp_path, dataset, [dict(prediction, **change)])
    assert not (tmp_path / "score").exists()


def test_coverage_and_comparison_identity(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    with pytest.raises(ValueError, match="coverage"):
        score(tmp_path, dataset, [prediction], "omitted", image_ids=[1])
    score(tmp_path, dataset, [prediction], "a")
    score(tmp_path, dataset, [prediction], "b")
    result = compare_scores(tmp_path / "a", tmp_path / "b", tmp_path / "comparison")
    assert result["metric_deltas_right_minus_left"]["segm"]["AP"] == 0
    score(tmp_path, dataset, [prediction], "partial", image_ids=[1], allow_partial=True)
    with pytest.raises(ValueError, match="incompatible"):
        compare_scores(tmp_path / "a", tmp_path / "partial", tmp_path / "invalid-comparison")


def test_prediction_record_order_does_not_change_metrics(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    predictions = [prediction, dict(prediction, score=.7), dict(prediction, image_id=2, score=.5)]
    a = score(tmp_path, dataset, predictions, "a")
    b = score(tmp_path, dataset, list(reversed(predictions)), "b")
    assert a["tasks"] == b["tasks"]


def test_prepared_image_tampering_is_rejected(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    Image.new("RGB", (64, 64), "white").save(tmp_path / "prepared/images/1.png")
    with pytest.raises(ValueError, match="hash"):
        score(tmp_path, dataset, [prediction])


def test_pool_and_bound_export_adapters_preserve_exact_truth(tmp_path):
    from helpers import write_derived_composer
    from dataset_generator_m1.config import load_profile
    from dataset_generator_m1.generator import generate_pool, GenerationOptions
    from dataset_generator_m1.exporter import export_pools, ExportOptions
    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 1}, "output": {"image_size": [96, 96]},
        "background_mixing": {"recipe_weights": {"direct": 1.0}}, "reporting": {"qa_samples": 0}})
    assert generate_pool(load_profile(config), tmp_path / "pool", GenerationOptions(display="quiet"))["status"] == "complete"
    export_pools([tmp_path / "pool"], tmp_path / "export", ExportOptions(task="segmentation", splits={"test": 1.0}))
    manifest = {"schema_version": 1, "format": "yolo-export", "source": "export", "domain": "synthetic", "role": "regression",
                "annotation_semantics": "visible", "split": "test", "pool_bindings": {"pool-000": "pool"}}
    path = tmp_path / "evaluation.json"
    path.write_text(json.dumps(manifest))
    result = prepare_dataset(path, tmp_path / "prepared")
    assert result["provenance"]["mask_reference"] == "exact-pool"
    assert result["provenance"]["export_fidelity"]["instances"] > 0
    assert result["metadata"]["1"]["recipe_id"] == "direct"
    assert result["metadata"]["1"]["effect_traces"]
    unbound = dict(manifest, pool_bindings={}, annotation_semantics="full")
    path.write_text(json.dumps(unbound))
    with pytest.raises(ValueError, match="semantics"):
        prepare_dataset(path, tmp_path / "wrong-semantics")
    path.write_text(json.dumps(manifest))
    export_pools([tmp_path / "pool"], tmp_path / "boxes", ExportOptions(task="detection", splits={"test": 1.0}))
    path.write_text(json.dumps(dict(unbound, source="boxes")))
    with pytest.raises(ValueError, match="visible box semantics"):
        prepare_dataset(path, tmp_path / "wrong-boxes")
    path.write_text(json.dumps(manifest))
    run = tmp_path / "pool/run.json"
    run.write_text(run.read_text()+" ")
    with pytest.raises(ValueError, match="hash"):
        prepare_dataset(path, tmp_path / "bad")


@pytest.mark.parametrize("counts", ["0", "1", "P", "!!!!", ""])
def test_truncated_compressed_masks_fail_before_native_decode(counts):
    with pytest.raises(ValueError, match="RLE"):
        instance_mask({"size": [4, 4], "counts": counts}, 4, 4)


def test_annotation_zero_is_rejected_before_backend_matching(tmp_path):
    dataset, _ = fixture_dataset(tmp_path)
    coco = dataset["ground_truth"]
    coco["annotations"][0]["id"] = 0
    with pytest.raises(ValueError, match="positive"):
        validate_coco(coco)


@pytest.mark.parametrize("format", ["pool", "yolo-export"])
def test_synthetic_sources_cannot_be_declared_real(tmp_path, format):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"schema_version": 1, "format": format, "domain": "real", "role": "held-out", "annotation_semantics": "visible"}))
    with pytest.raises(ValueError, match="synthetic"):
        prepare_dataset(path, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_prediction_content_has_identity_independent_of_manifest(tmp_path):
    dataset, prediction = fixture_dataset(tmp_path)
    a = score(tmp_path, dataset, [prediction], "a")
    b = score(tmp_path, dataset, [], "b")
    assert a["prediction_file_sha256"] != b["prediction_file_sha256"]
    assert a["normalized_predictions_sha256"] != b["normalized_predictions_sha256"]


@pytest.mark.parametrize('box', [[0, 0, 31, 20], [65, 76, 31, 20], [0, 76, 2, 20], [94, 0, 2, 20]])
def test_repository_detection_export_rounding_at_borders(tmp_path, box):
    from dataset_generator_m1.evaluation_io import _from_export
    root = tmp_path
    (root/'images/test').mkdir(parents=True)
    (root/'labels/test').mkdir(parents=True)
    Image.new('RGB', (96, 96)).save(root/'images/test/edge.png')
    x, y, w, h = box
    label = f'0 {(x+w/2)/96:.6f} {(y+h/2)/96:.6f} {w/96:.6f} {h/96:.6f}'
    (root/'labels/test/edge.txt').write_text(label)
    manifest = {'splits': {'test': 1}, 'task': 'detection', 'classes': ['pad'],
                'samples': [{'split':'test','filename':'edge.png','sample_id':'s','pool_sample_key':'p/s','source_pool_id':'p'}]}
    (root/'export.json').write_text(json.dumps(manifest))
    coco, *_ = _from_export(root, {'split':'test'}, root)
    validate_coco(coco)
    assert coco['annotations'][0]['bbox'] == pytest.approx(box, abs=.0001)
    (root/'labels/test/edge.txt').write_text('0 0 0.5 0.1 0.2')
    with pytest.raises(ValueError, match='outside'):
        _from_export(root, {'split':'test'}, root)


def test_two_class_pad_and_historical_one_class_pad_evaluation(tmp_path):
    from helpers import write_derived_composer
    from test_pad_workflow import _write_historical_one_class_pad_pool
    from dataset_generator_m1.config import load_profile
    from dataset_generator_m1.generator import generate_pool, GenerationOptions
    from dataset_generator_m1.exporter import export_pools, ExportOptions

    config = write_derived_composer(tmp_path, "landing-pad", {
        "run": {"num_images": 4, "max_candidate_attempts": 5},
        "output": {"image_size": [96, 96], "image_format": "png"},
        "sampling": {"instances_per_image": [2, 2], "foreground_size": [0.18, 0.18], "count_policy": "require-count"},
        "background_mixing": {"recipe_weights": {"direct": 1.0}},
        "reporting": {"qa_samples": 0},
    })
    two_class_pool = tmp_path / "two-class-pool"
    assert generate_pool(load_profile(config), two_class_pool, GenerationOptions(display="quiet"))["status"] == "complete"
    pool_samples = [json.loads(line) for line in (two_class_pool / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    expected_cat_ids = [ann["class_id"] for sample in pool_samples for ann in sample["annotations"]]
    assert set(expected_cat_ids) == {0, 1}

    pool_manifest = tmp_path / "two-class-pool-manifest.json"
    pool_manifest.write_text(json.dumps({
        "schema_version": 1, "format": "pool", "source": str(two_class_pool),
        "domain": "synthetic", "role": "regression", "annotation_semantics": "visible",
    }), encoding="utf-8")
    prepared_pool = prepare_dataset(pool_manifest, tmp_path / "prepared-two-class-pool")
    assert prepared_pool["ground_truth"]["categories"] == [
        {"id": 0, "name": "landing_base"},
        {"id": 1, "name": "takeoff_base"},
    ]
    assert [a["category_id"] for a in prepared_pool["ground_truth"]["annotations"]] == expected_cat_ids

    export_pools([two_class_pool], tmp_path / "two-class-export", ExportOptions(task="segmentation", splits={"test": 1.0}))
    export_manifest = tmp_path / "two-class-export-manifest.json"
    export_manifest.write_text(json.dumps({
        "schema_version": 1, "format": "yolo-export", "source": "two-class-export",
        "domain": "synthetic", "role": "regression", "annotation_semantics": "visible",
        "split": "test", "pool_bindings": {"pool-000": "two-class-pool"},
    }), encoding="utf-8")
    prepared_export = prepare_dataset(export_manifest, tmp_path / "prepared-two-class-export")
    assert prepared_export["ground_truth"]["categories"] == [
        {"id": 0, "name": "landing_base"},
        {"id": 1, "name": "takeoff_base"},
    ]
    def score_oracle(prepared_dir: Path, prepared_data: dict, name: str):
        preds = [
            {**{k: a[k] for k in ("image_id", "category_id", "bbox", "segmentation")}, "score": 0.99}
            for a in prepared_data["ground_truth"]["annotations"]
        ]
        (tmp_path / f"{name}-preds.json").write_text(json.dumps(preds), encoding="utf-8")
        manifest_file = tmp_path / f"{name}-manifest.json"
        manifest_file.write_text(json.dumps({
            "schema_version": 1,
            "dataset_sha256": prepared_data["dataset_sha256"],
            "image_ids": [img["id"] for img in prepared_data["ground_truth"]["images"]],
            "predictions": f"{name}-preds.json",
        }), encoding="utf-8")
        return score_dataset(prepared_dir, manifest_file, tmp_path / name)

    two_class_score = score_oracle(tmp_path / "prepared-two-class-export", prepared_export, "two-class-score")
    assert two_class_score["tasks"]["segm"]["metrics"]["AP"] == pytest.approx(1.0)
    assert [row["name"] for row in two_class_score["tasks"]["segm"]["per_class"]] == ["landing_base", "takeoff_base"]
    assert all(row["AP"] == pytest.approx(1.0) for row in two_class_score["tasks"]["segm"]["per_class"])

    hist_pool = tmp_path / "historical-pad-pool"
    _write_historical_one_class_pad_pool(hist_pool, schema_version=2)
    hist_manifest = tmp_path / "historical-manifest.json"
    hist_manifest.write_text(json.dumps({
        "schema_version": 1, "format": "pool", "source": str(hist_pool),
        "domain": "synthetic", "role": "regression", "annotation_semantics": "visible",
    }), encoding="utf-8")
    prepared_hist = prepare_dataset(hist_manifest, tmp_path / "prepared-hist")
    assert prepared_hist["ground_truth"]["categories"] == [{"id": 0, "name": "pad"}]
    hist_score = score_oracle(tmp_path / "prepared-hist", prepared_hist, "hist-score")
    assert hist_score["tasks"]["segm"]["metrics"]["AP"] == pytest.approx(1.0)

    with pytest.raises(ValueError, match="incompatible"):
        compare_scores(tmp_path / "hist-score", tmp_path / "two-class-score", tmp_path / "bad-compare")
