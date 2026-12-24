"""Rotation is part of the placement transform, so it must not change object size."""
from dataclasses import replace

import cv2
import numpy as np
import pytest
from PIL import Image

from dataset_generator_m1.assets import _content_box, build_asset_catalog
from dataset_generator_m1.backgrounds import BackgroundSynthesizer
from dataset_generator_m1.config import load_profile
from dataset_generator_m1.models import AppearanceConfig, OutputConfig, SamplingConfig
from dataset_generator_m1.scene import ScenePlanner, SceneRenderer

LONG_SIDE = 0.4
OUTPUT = 400


@pytest.fixture(scope="module")
def scene():
    resolved = load_profile("examples/configs/landing-pad_minimal.yaml")
    profile = resolved.profile.model_copy(update={
        "output": OutputConfig(image_size=(OUTPUT, OUTPUT)),
        "appearance": AppearanceConfig(),
        "sampling": SamplingConfig(instances_per_image=(1, 1), foreground_size=(LONG_SIDE, LONG_SIDE)),
    })
    profile = profile.model_copy(update={"run": profile.run.model_copy(update={"negative_fraction": 0.0})})
    resolved = resolved.model_copy(update={"profile": profile})
    catalog = build_asset_catalog(resolved)
    for attempt in range(20):
        plan = ScenePlanner(resolved, catalog).plan(0, attempt)
        if plan.instances:
            break
    background = BackgroundSynthesizer(catalog, resolved.recipes).synthesize(
        plan.recipe_id, plan.canvas_size, np.random.default_rng(1))
    # A pure scale from camera to output keeps lengths measurable.
    x, y, width, height = plan.camera_rect
    camera = np.array([[OUTPUT / width, 0, -x * OUTPUT / width], [0, OUTPUT / height, -y * OUTPUT / height], [0, 0, 1.0]])
    plan = replace(plan, scene_to_output=camera, occluders=(), distractors=())
    return resolved, plan, background


def render(scene, tmp_path, artwork, angle):
    resolved, plan, background = scene
    path = tmp_path / f"artwork-{len(list(tmp_path.iterdir()))}.png"
    Image.fromarray(artwork).save(path)
    x, y, width, height = plan.camera_rect
    asset = replace(plan.instances[0].asset, path=path, width=artwork.shape[1], height=artwork.shape[0],
                    content_box=_content_box(path, resolved.family.annotation.alpha_threshold))
    instance = replace(plan.instances[0], asset=asset, center=(x + width / 2, y + height / 2), angle_degrees=angle)
    rendered = SceneRenderer(resolved).render(replace(plan, instances=(instance,)), background)
    return rendered.annotations[0], rendered.full_coverages[0] > 127


def artwork(width, height, margin=0):
    image = np.zeros((height + 2 * margin, width + 2 * margin, 4), np.uint8)
    image[margin:margin + height, margin:margin + width] = (200, 40, 40, 255)
    return image


@pytest.mark.parametrize("size", [(300, 300), (400, 100), (100, 400), (80, 60)])
@pytest.mark.parametrize("angle", [0.0, 17.0, 45.0, 90.0, -130.0])
def test_side_lengths_do_not_depend_on_rotation(scene, tmp_path, size, angle):
    annotation, mask = render(scene, tmp_path, artwork(*size), angle)
    expected = LONG_SIDE * OUTPUT
    points = cv2.findNonZero(mask.astype(np.uint8))
    # minAreaRect joins pixel centres; area is independent of that convention.
    assert mask.sum() == pytest.approx(expected**2 * min(size) / max(size), rel=0.02)
    assert max(cv2.minAreaRect(points)[1]) == pytest.approx(expected - 1, abs=1.6)
    # Pixels at the tip of a rotated corner are less than half covered.
    assert annotation.visible_bbox_fraction > 0.95


def test_transparent_margins_do_not_shrink_the_object(scene, tmp_path):
    _, tight = render(scene, tmp_path, artwork(300, 200), 30.0)
    _, padded = render(scene, tmp_path, artwork(300, 200, margin=90), 30.0)
    assert np.logical_and(tight, padded).sum() / np.logical_or(tight, padded).sum() > 0.99


def test_rotated_disc_is_not_mistaken_for_a_clipped_square(scene, tmp_path):
    disc = np.zeros((300, 300, 4), np.uint8)
    cv2.circle(disc, (150, 150), 149, (20, 90, 200, 255), -1)
    annotation, _ = render(scene, tmp_path, disc, 45.0)
    assert annotation.visible_bbox_fraction > 0.98


@pytest.mark.parametrize("angle", [0.0, 33.0, -110.0])
def test_recorded_matrix_maps_original_artwork_points(scene, tmp_path, angle):
    # An L shape has no symmetry that could hide a flipped or misplaced matrix.
    shape = artwork(300, 200, margin=25)
    shape[25:145, 145:325] = 0
    outline = np.array([[25, 25], [145, 25], [145, 145], [325, 145], [325, 225], [25, 225]], np.float64) - 0.5
    annotation, mask = render(scene, tmp_path, shape, angle)
    projected = cv2.perspectiveTransform(outline[None], annotation.asset_to_output)[0]
    # fillPoly also paints the border, so draw at 16 times the size and sample pixel centres.
    enlarged = np.zeros((OUTPUT * 16, OUTPUT * 16), np.uint8)
    cv2.fillPoly(enlarged, [np.rint((projected + 0.5) * 16 - 0.5).astype(np.int32)], 1)
    expected = enlarged[8::16, 8::16]
    assert np.logical_and(mask, expected).sum() / np.logical_or(mask, expected).sum() > 0.98


def test_planned_size_uses_the_longest_side(scene):
    _, plan, _ = scene
    instance = plan.instances[0]
    for width, height in ((400, 100), (100, 400)):
        asset = replace(instance.asset, content_box=(5, 7, 5 + width, 7 + height))
        assert max(replace(instance, asset=asset).size(1000)) == pytest.approx(1000 * LONG_SIDE)
