from collections import Counter
import cv2
import numpy as np
import pytest

from dataset_generator_m1.bag_pilot import plan_jobs, visible_obb, QUOTAS, NEGATIVES
from dataset_generator_m1.bag_export import annotation, validation_ids


def plan(seed):
    jobs = [dict(id=str(index), treatment={}) for index in range(100)]
    plan_jobs(jobs, seed, ["bent", "full", "plain"], "dummy")
    return jobs


def test_mix_is_stable_and_supports_are_separated():
    jobs = plan(1212)
    assert jobs == plan(1212) and jobs != plan(1213)
    assert Counter(job["bag"]["kind"] for job in jobs) == QUOTAS
    validation = validation_ids(jobs, 1212)
    assert len(validation) == 20
    assert sum(job["scene"]["negative"] for job in jobs if job["id"] in validation) == 2
    for job in jobs:
        spec = job["bag"]
        assert job["scene"]["negative"] == (spec["kind"] in NEGATIVES)
        assert bool(job["scene"]["objects"]) == (spec["kind"] != "bare")
        if spec["variant"]:
            assert max(map(abs, spec["center"])) + .11 < .5
        for prop in spec["props"]:
            if spec["kind"] == "inside":
                assert abs(prop["center"][0]-spec["center"][0]) > .20
            if spec["kind"] == "outside":
                assert abs(prop["center"][0]) - .09 > .5


def test_visible_rectangle_uses_pixel_edges_and_non_square_normalization():
    mask = np.zeros((30,80),bool)
    mask[4:15,12:48]=True
    assert np.allclose(visible_obb(mask)*[80,30], [[12,4],[48,4],[48,15],[12,15]])


def test_rotated_mask_and_negative_export(tmp_path):
    mask = np.zeros((1,96,120),np.uint8)
    cv2.fillConvexPoly(mask[0],cv2.boxPoints(((60,48),(56,17),33)).astype(np.int32),1)
    np.savez(tmp_path/"masks.npz", visible=mask.astype(bool), full=mask.astype(bool))
    label, stats = annotation(tmp_path,False,(120,96))
    assert len(label.split()) == 9 and stats["visible_fraction"] == 1
    assert np.allclose(sorted(stats["sides_px"]),[17,56],atol=3)
    empty = np.empty((0,96,120),bool)
    np.savez(tmp_path/"masks.npz",visible=empty,full=empty)
    assert annotation(tmp_path,True,(120,96)) == ("",None)
    with pytest.raises(ValueError):
        annotation(tmp_path,False,(120,96))


def test_invalid_geometry_is_not_clamped():
    mask = np.zeros((60,60),np.uint8)
    cv2.fillConvexPoly(mask,np.array([[0,4],[30,0],[40,30],[5,40]]),1)
    with pytest.raises(ValueError,match="clipped"):
        visible_obb(mask)


def test_camera_variety_and_distractor_clearances():
    jobs = plan(121226)
    assert {p["kind"] for j in jobs for p in j["bag"]["props"]} == {
        "case", "phone", "pack", "remote", "cord"}
    assert {bool(j["bag"]["tile_m"]) for j in jobs} == {True, False}
    offsets = []
    for job in jobs:
        spec = job["bag"]
        for panel in job["scene"]["objects"]:
            offsets.append(np.linalg.norm(np.array(panel["center"])-.5))
        props = spec["props"]
        for i, prop in enumerate(props):
            for other in props[:i]:
                assert np.linalg.norm(np.subtract(prop["center"], other["center"])) > .19
            if spec["kind"] == "inside":
                assert max(map(abs, prop["center"])) + .09 < .5
    assert min(offsets) >= .035 and .2 < max(offsets) <= .24


def test_matched_policies_change_types_but_keep_geometry():
    arms = []
    for policy in ("legacy", "distinct", "balanced"):
        jobs = [dict(id=str(i), treatment={}) for i in range(100)]
        plan_jobs(jobs, 131226, ["nominal", "twisted"], "pad", policy)
        assert any(j["bag"]["kind"]=="empty" and j["bag"]["props"] for j in jobs)
        for job in jobs:
            bag = job["bag"]
            positions = [bag["center"]] if bag["variant"] else []
            for prop in bag["props"]:
                pt = prop["center"]
                assert all(np.linalg.norm(np.subtract(pt, other)) > .22 for other in positions)
                assert (max(map(abs,pt)) > .61) == (bag["kind"] == "outside")
                if policy == "distinct":
                    assert prop["kind"] in {"cone","roll","cord"}
                positions.append(pt)
                del prop["kind"]
            del bag["policy"]
        arms.append(jobs)
    assert arms[0] == arms[1] == arms[2]


def test_expanded_recipe_is_reproducible():
    def sample():
        jobs = [dict(id=str(i), treatment={}) for i in range(100)]
        plan_jobs(jobs, 231226, ["nominal"], "pad", "balanced", expanded=True)
        return jobs
    jobs = sample()
    assert jobs == sample()
    assert any(job["casters"] for job in jobs)
    assert any(job["bag"].get("lamp") for job in jobs)
    assert any(job["treatment"]["view_degrees"] > 49 for job in jobs)
    assert {job["bag"]["blur"] for job in jobs} == {0, 3, 5}


@pytest.mark.parametrize("size,minimum", [((256, 256), 10), ((256, 512), 20), ((512, 512), 40), ((640, 640), 40)])
def test_prop_visibility_scales_without_relaxing_pad_or_legacy_checks(size, minimum):
    from dataset_generator_m1.bag_pilot import context_visible

    jobs = [dict(id=str(i), treatment={}) for i in range(100)]
    plan_jobs(jobs, 121226, ["plain"], "dummy", resolution=size)
    spec = jobs[0]["bag"]
    assert spec["prop_min_pixels"] == minimum
    pixels = {"pad": 40, "cord": minimum}
    placement = dict(props=["cord"], panels=["pad"], context_pixels=pixels)
    assert context_visible(spec, placement)
    assert context_visible({}, placement) == (minimum == 40)
    pixels["pad"] = 39
    assert not context_visible(spec, placement)
    pixels.update(pad=40, cord=minimum-1)
    assert not context_visible(spec, placement)
    del pixels["cord"]
    assert not context_visible(spec, placement)


def test_obb_export_requires_lease_and_incomplete_study_stays_open(tmp_path, monkeypatch):
    from dataset_generator_m1 import bag_export
    from dataset_generator_m1.ownership import CoordinatorLease

    out = tmp_path / "obb"
    with CoordinatorLease(tmp_path), pytest.raises(RuntimeError, match="active coordinator"):
        bag_export.export(tmp_path, out)
    monkeypatch.setattr(bag_export, "load_study", lambda root: {"contract": {"bag_library": {}}, "jobs": []})
    with pytest.raises(ValueError, match="Incomplete accepted mix"):
        bag_export.export(tmp_path, out)
    assert not out.exists()
    assert not (tmp_path / "obb-export.json").exists()


def test_obb_export_freezes_missing_jobs(tmp_path, monkeypatch):
    from dataset_generator_m1 import blender_pilot as pilot

    study = {"jobs": [{"id": "missing"}]}
    monkeypatch.setattr(pilot, "load_study", lambda root: study)
    monkeypatch.setattr(pilot, "validate_inputs", lambda *args: None)
    (tmp_path / "obb-export.json").write_text("{}")
    with pytest.raises(ValueError, match="frozen"):
        pilot.run_study(tmp_path, None, None)


@pytest.mark.parametrize("pool_mode", ["canonical", "historical"])
def test_prepare_bags_supports_canonical_and_historical_references_and_requires_landing_first(tmp_path, pool_mode):
    import json
    from PIL import Image
    from dataset_generator_m1.bag_pilot import prepare_bags
    from dataset_generator_m1.blender_pilot import digest_file, export_coco

    landing = tmp_path / "landing-base.png"
    Image.fromarray(np.full((16, 16, 4), 255, np.uint8)).save(landing)
    takeoff = tmp_path / "takeoff-base.png"
    Image.fromarray(np.full((16, 16, 3), 254, np.uint8)).save(takeoff)
    landing_sha = digest_file(landing)

    pool = tmp_path / "pool"
    pool.mkdir()
    (pool / "images").mkdir()
    (pool / "qa").mkdir()
    (pool / "qa/index.html").write_text("<html></html>")
    for name in ("rejections.jsonl", "metrics.jsonl", "control-events.jsonl"):
        (pool / name).write_text("")
    (pool / "control.json").write_text(json.dumps({"desired_state": "complete", "actual_state": "complete"}))
    classes = ["landing_base", "takeoff_base"] if pool_mode == "canonical" else ["pad"]
    (pool / "run.json").write_text(json.dumps({
        "schema_version": 1,
        "contract_hash": "bag-ref",
        "family": {"name": "landing-pad", "classes": classes},
        "profile": {"run": {"num_images": 1}, "output": {"image_size": [32, 32]}},
    }))
    (pool / "summary.json").write_text(json.dumps({
        "status": "complete", "accepted_samples": 1, "contract_hash": "bag-ref",
    }))
    Image.fromarray(np.full((32, 32, 3), 90, np.uint8)).save(pool / "images/0.png")
    (pool / "samples.jsonl").write_text(json.dumps({
        "sample_id": "s0",
        "image_path": "images/0.png",
        "intentional_negative": False,
        "annotations": [{
            "instance_id": "s0-0",
            "class_id": 0,
            "class_name": "landing_base" if pool_mode == "canonical" else "pad",
            "bbox": [4, 4, 20, 20],
            "normalized_bbox": [0.375, 0.375, 0.5, 0.5],
            "source_asset": "root0/landing-base.png",
            "source_content_hash": landing_sha,
        }],
    }) + "\n")

    ground_dir = tmp_path / "Ground068"
    ground_dir.mkdir()
    (ground_dir / "color.jpg").write_bytes(b"ground")
    ground_manifest = tmp_path / "Ground068.json"
    ground_manifest.write_text(json.dumps({
        "asset_id": "Ground068", "license": "CC0-1.0",
        "maps": {"color": {"sha256": digest_file(ground_dir / "color.jpg")}},
    }))
    hdr = tmp_path / "sky.hdr"
    hdr.write_bytes(b"hdr")
    env_manifest = tmp_path / "sky.json"
    env_manifest.write_text(json.dumps({
        "asset_id": "sky", "license": "CC0-1.0",
        "path": "sky.hdr", "sha256": digest_file(hdr),
    }))

    library = tmp_path / "library"
    library.mkdir()
    blend = library / "lipobags.blend"
    blend.write_bytes(b"fake-blend")
    (library / "catalog.json").write_text(json.dumps({
        "schema_version": 1,
        "library": "lipobags.blend",
        "sha256": digest_file(blend),
        "variants": ["nominal", "full"],
    }))

    cfg = {
        "reference_pool": str(pool),
        "artwork": [str(landing), str(takeoff)],
        "grounds": [{"material_file": str(ground_manifest)}],
        "environments": [str(env_manifest)],
        "scenes": 100,
        "quality_treatments": [],
        "treatments": [{"id": "base"}],
    }
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps(cfg))
    study_dir = tmp_path / "bag-study"
    study = prepare_bags(cfg_path, library, study_dir, policy="balanced")
    assert len(study["jobs"]) == 100
    assert "bag_library" in study["contract"]
    assert "categories" not in study["contract"]
    with pytest.raises(ValueError, match="OBB exporter"):
        export_coco(study_dir)

    # Even with square takeoff-base.png, Lipobag requires landing_base first in artwork.
    bad_cfg = tmp_path / "bad-config.json"
    bad_cfg.write_text(json.dumps({**cfg, "artwork": [str(takeoff), str(landing)]}))
    with pytest.raises(ValueError, match="square landing artwork first"):
        prepare_bags(bad_cfg, library, tmp_path / "bad-study")
