import cv2
import numpy as np
import pytest
import yaml

from dataset_generator_m1.config import _family_path
from dataset_generator_m1.models import AnnotationPolicy, FamilyDefinition
from dataset_generator_m1.scene import _bbox_from_mask


@pytest.mark.parametrize('name', ['landing', 'landing-pad', 'manometro'])
def test_builtin_families_measure_objects_at_half_coverage(name):
    family = FamilyDefinition.model_validate(yaml.safe_load(_family_path(name).read_text(encoding='utf-8')))
    assert family.annotation.alpha_threshold == 127 == AnnotationPolicy().alpha_threshold


def test_half_coverage_boxes_match_true_size_on_average():
    """Fractional placement must not make boxes systematically larger than the object."""
    alpha = np.full((80, 80), 255, np.uint8)
    rng = np.random.default_rng(4)
    excess = {8: [], 127: []}
    for _ in range(200):
        scale, (x, y) = rng.uniform(.5, 1.2), rng.uniform(20, 21, 2)
        # Pixel-centre convention: source edges -0.5 and 79.5 map to a width of exactly 80 * scale.
        warped = cv2.warpAffine(alpha, np.float64([[scale, 0, x], [0, scale, y]]), (140, 140), flags=cv2.INTER_LINEAR)
        for threshold, values in excess.items():
            x1, _, x2, _ = _bbox_from_mask(warped, threshold)
            values.append((x2 - x1) - 80 * scale)
    assert abs(np.mean(excess[127])) < .1
    assert np.mean(excess[8]) > .5
