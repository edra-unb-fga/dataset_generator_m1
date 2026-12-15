from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.config import load_profile


def test_catalog_validates_and_maps_all_landing_assets() -> None:
    resolved = load_profile("examples/configs/landing_minimal.yaml")

    catalog = build_asset_catalog(resolved)

    assert len(catalog.backgrounds) == 82
    assert len(catalog.foregrounds) == 18
    assert len(catalog.fingerprint) == 64
    assert {asset.class_name for asset in catalog.foregrounds} == set(resolved.family.classes)
    assert {asset.group for asset in catalog.foregrounds} == {"numeros", "gabaritos"}


def test_catalog_keeps_stable_manometro_class_ids() -> None:
    resolved = load_profile("examples/configs/manometro_minimal.yaml")

    catalog = build_asset_catalog(resolved)

    by_name = {asset.path.name: asset for asset in catalog.foregrounds}
    assert by_name["manometer_59_5.png"].class_id == 2
    assert by_name["manometer_59_5.png"].class_name == "40-60"


def test_catalog_maps_landing_pad_designs_to_canonical_class_ids() -> None:
    resolved = load_profile("examples/configs/landing-pad_minimal.yaml")

    catalog = build_asset_catalog(resolved)

    assert catalog.class_names == ("landing_base", "takeoff_base")
    assert catalog.quality.class_counts == {"landing_base": 1, "takeoff_base": 1}
    by_name = {asset.path.name: asset for asset in catalog.foregrounds}
    assert set(by_name) == {"landing-base.png", "takeoff-base.png"}
    assert by_name["landing-base.png"].class_id == 0
    assert by_name["landing-base.png"].class_name == "landing_base"
    assert (by_name["landing-base.png"].width, by_name["landing-base.png"].height) == (500, 500)
    assert by_name["takeoff-base.png"].class_id == 1
    assert by_name["takeoff-base.png"].class_name == "takeoff_base"
    assert (by_name["takeoff-base.png"].width, by_name["takeoff-base.png"].height) == (1000, 750)
