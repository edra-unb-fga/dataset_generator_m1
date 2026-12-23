"""Rendering/annotation upgrade boundary; old pools remain readable, never mixed by resume."""
RENDERER_SEMANTICS = 'planar-surface-v3.2'


def contract_profile(profile) -> dict:
    """Keep omitted legacy resampling byte-compatible with pre-option contracts.

    Legacy-equivalent default options are elided. Other defaults and explicit
    source-file hashes keep their historical strict-resume meaning.
    """
    payload = profile.model_dump(mode="json")
    if payload["scene"].get("foreground_resampling") == "legacy":
        payload["scene"].pop("foreground_resampling")
    if payload["scene"].get("compositing") == "legacy":
        payload["scene"].pop("compositing")
    if payload["scene"].get("foreground_context") is None:
        payload["scene"].pop("foreground_context", None)
    if payload["scene"].get("distractors") is None:
        payload["scene"].pop("distractors", None)
    # Mixed runs now fix empty/non-empty per slot; all-positive and all-empty runs are unaffected.
    if 0 < payload["run"]["negative_fraction"] < 1:
        payload["run"]["negative_sampling"] = "per-slot"
    occlusion = payload["scene"].get("occlusion")
    if occlusion is not None and occlusion.get("visibility_policy") == "legacy":
        occlusion.pop("visibility_policy")
    return payload


def derived_profile_payload(payload: dict) -> dict:
    """Keep legacy derived workflow hashes compatible with their historical payload.

    Those workflows historically included foreground_resampling even in legacy mode;
    only the newly added default compositing field is omitted here.
    """
    result = {**payload, "scene": dict(payload["scene"])}
    if result["scene"].get("compositing") == "legacy":
        result["scene"].pop("compositing")
    if result["scene"].get("foreground_context") is None:
        result["scene"].pop("foreground_context", None)
    if result["scene"].get("distractors") is None:
        result["scene"].pop("distractors", None)
    occlusion = result["scene"].get("occlusion")
    if occlusion is not None and occlusion.get("visibility_policy") == "legacy":
        result["scene"]["occlusion"] = {k: v for k, v in occlusion.items() if k != "visibility_policy"}
    return result
