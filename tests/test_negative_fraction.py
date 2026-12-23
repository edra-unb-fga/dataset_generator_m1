import pytest

from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.renderer_version import contract_profile
from dataset_generator_m1.scene import SceneRejected, ScenePlanner
from test_scene_occlusion import setup_scene


def with_fraction(fraction):
    resolved, _, _ = setup_scene()
    run = resolved.profile.run.model_copy(update={'negative_fraction': fraction})
    return resolved.model_copy(update={'profile': resolved.profile.model_copy(update={'run': run})})


def test_retries_never_change_whether_a_slot_is_empty():
    resolved = with_fraction(.5)
    planner = ScenePlanner(resolved, build_asset_catalog(resolved))
    states = []
    for slot in range(40):
        seen = set()
        for attempt in range(6):
            try:
                seen.add(planner.plan(slot, attempt).intentional_negative)
            except SceneRejected:
                continue
        assert len(seen) == 1
        states.extend(seen)
    assert 10 <= sum(states) <= 30


@pytest.mark.parametrize('fraction', [0., 1.])
def test_unmixed_runs_keep_their_contract(fraction):
    assert 'negative_sampling' not in contract_profile(with_fraction(fraction).profile)['run']


def test_mixed_runs_do_not_resume_older_pools():
    assert contract_profile(with_fraction(.125).profile)['run']['negative_sampling'] == 'per-slot'
