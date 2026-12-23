from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from dataset_generator_m1.models import SceneDistractorConfig
from dataset_generator_m1.renderer_version import contract_profile, derived_profile_payload
from dataset_generator_m1.scene import ScenePlanner, SceneRenderer
from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.scene_distractors import composite_distractors, sample_distractors
from test_scene_occlusion import setup_scene

CAMERA = (32., 32., 128., 128.)


def with_distractors(resolved, config):
    scene = resolved.profile.scene.model_copy(update={'occlusion': None, 'distractors': config})
    return resolved.model_copy(update={'profile': resolved.profile.model_copy(update={'scene': scene})})


def test_disabled_option_keeps_historical_contract_payloads():
    resolved, _, _ = setup_scene()
    plain = with_distractors(resolved, None).profile
    assert 'distractors' not in contract_profile(plain)['scene']
    assert 'distractors' not in derived_profile_payload(plain.model_dump(mode='json'))['scene']
    enabled = with_distractors(resolved, SceneDistractorConfig()).profile
    assert contract_profile(enabled)['scene']['distractors']['count'] == [1, 4]


def test_independent_stream_leaves_targets_and_camera_unchanged():
    resolved, _, _ = setup_scene()
    catalog = build_asset_catalog(resolved)
    off = ScenePlanner(with_distractors(resolved, None), catalog).plan(3, 0)
    on = ScenePlanner(with_distractors(resolved, SceneDistractorConfig(probability=1)), catalog).plan(3, 0)
    assert on.distractors and not off.distractors
    assert on.instances == off.instances and np.array_equal(on.scene_to_output, off.scene_to_output)
    assert on.geometry_signature() != off.geometry_signature()
    assert on.distractors == ScenePlanner(
        with_distractors(resolved, SceneDistractorConfig(probability=1)), catalog).plan(3, 0).distractors


def test_objects_stay_clear_of_targets_and_each_other():
    config = SceneDistractorConfig(probability=1, count=(6, 6), size_fraction=(.05, .3), clearance=.02)
    target = (96., 96., 30.)
    seen = set()
    for seed in range(80):
        layers = sample_distractors(config, CAMERA, [target], np.random.default_rng(seed))
        circles = [target, *((*layer.center, layer.radius) for layer in layers)]
        seen.update(layer.kind for layer in layers)
        for i, a in enumerate(circles):
            for b in circles[i+1:]:
                assert np.hypot(a[0]-b[0], a[1]-b[1]) >= a[2]+b[2]+.02*128-1e-9
        for layer in layers:
            points = np.concatenate([np.array(p) for p, _ in layer.shapes])
            assert np.hypot(*(points-layer.center).T).max() <= layer.radius+1e-6
    assert seen == {'sign', 'box', 'lid', 'marking'}


def test_impossible_clearance_drops_objects_instead_of_candidate():
    config = SceneDistractorConfig(probability=1)
    assert sample_distractors(config, CAMERA, [(96., 96., 500.)], np.random.default_rng(0)) == ()


@pytest.mark.parametrize('compositing', ['legacy', 'linear-srgb'])
def test_rendering_changes_ground_only_and_never_labels(compositing):
    resolved, plan, bg = setup_scene()
    config = SceneDistractorConfig(probability=1, count=(4, 4))
    target = (*plan.instances[0].center, 128*.25*2**.5/2)
    layers = next(found for found in (sample_distractors(config, CAMERA, [target], np.random.default_rng(s))
                                      for s in range(50)) if len(found) == 4)
    resolved = with_distractors(resolved, config)
    resolved = resolved.model_copy(update={'profile': resolved.profile.model_copy(update={
        'scene': resolved.profile.scene.model_copy(update={'compositing': compositing})})})
    off = SceneRenderer(resolved).render(plan, bg)
    on = SceneRenderer(resolved).render(replace(plan, distractors=layers), bg)
    assert [a.bbox for a in on.annotations] == [a.bbox for a in off.annotations]
    for a, b in zip(on.visible_coverages, off.visible_coverages):
        assert np.array_equal(a, b)
    opaque = on.visible_coverages[0] == 255
    assert np.array_equal(on.image[opaque], off.image[opaque])
    assert not np.array_equal(on.image, off.image)
    assert len(on.scene_effects['distractors']['objects']) == 4


def test_projection_uses_shared_homography_and_does_not_mutate_input():
    layers = sample_distractors(SceneDistractorConfig(probability=1, count=(1, 1), kinds=('box',), shade=0),
                                (0., 0., 128., 128.), [], np.random.default_rng(4))
    source = np.full((160, 160, 3), 128, np.uint8)
    base = composite_distractors(source, layers, np.eye(3))
    moved = composite_distractors(source, layers, np.array([[1., 0, 9], [0, 1, 5], [0, 0, 1]]))
    assert (source == 128).all() and not np.array_equal(base, source)
    assert np.array_equal(base[:150, :150], moved[5:155, 9:159])
    outside = composite_distractors(source, layers, np.array([[1., 0, 900], [0, 1, 0], [0, 0, 1]]))
    assert np.array_equal(outside, source)
    with pytest.raises(ValueError, match='raster range'):
        composite_distractors(source, layers, np.array([[1e9, 0, 0], [0, 1e9, 0], [0, 0, 1]]))


@pytest.mark.parametrize('values', [{'count': (0, 2)}, {'count': (3, 2)}, {'count': (1, 17)}, {'kinds': ()},
                                    {'kinds': ('box', 'box')}, {'size_fraction': (.1, 1.2)}, {'aspect': (.5, 1.5)}])
def test_invalid_configuration_is_rejected(values):
    with pytest.raises(ValidationError):
        SceneDistractorConfig(**values)
