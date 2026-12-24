"""Follow docs/FIRST_OBJECT.md outside the repository, using only what the package ships."""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image, ImageDraw

from dataset_generator_m1.assets import build_asset_catalog
from dataset_generator_m1.catalog import list_profiles
from dataset_generator_m1.config import load_profile
from dataset_generator_m1.configurator import copy_composer, default_composer, save_composer

ROOT = Path(__file__).parents[1]
FAMILY = "schema_version: 1\nname: badge\nclasses: [badge]\n"


def workspace(root: Path, family: str = FAMILY, artwork: tuple[str, ...] = ("badge.png",)) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "badge.yaml").write_text(family, encoding="utf-8")
    for index, name in enumerate(artwork):
        image = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse((5, 5, 195, 115), fill=(220, 40 + 60 * index, 60, 255), outline="white", width=6)
        path = root / "foregrounds" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
    (root / "backgrounds").mkdir()
    for index in range(1, 4):
        noise = np.random.default_rng(index).integers(60, 190, (40, 40, 3), dtype=np.uint8)
        Image.fromarray(noise).resize((400, 400)).save(root / "backgrounds" / f"floor-{index}.jpg")
    return root


def test_guide_goes_from_one_picture_to_a_training_dataset(tmp_path: Path) -> None:
    guide = (ROOT / "docs/FIRST_OBJECT.md").read_text(encoding="utf-8")
    assert f"Save this as `badge.yaml`:\n\n```yaml\n{FAMILY}```" in guide
    commands = re.findall(r"^dataset-generator-m1 (.+)$", guide, flags=re.MULTILINE)
    assert [line.split()[0] for line in commands] == ["configure", "validate", "generate", "run", "export"]

    root = workspace(tmp_path / "my-dataset")
    # CI sets GUIDE_PYTHON to an environment that has only the built wheel.
    installed = os.environ.get("GUIDE_PYTHON")
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    if not installed:
        environment["PYTHONPATH"] = str(ROOT / "src")
    for line in commands:
        arguments = shlex.split(line)
        if arguments[0] == "generate":
            arguments += ["--set", "output.image_size=[320,320]"]
        result = subprocess.run(
            [installed or sys.executable, "-m", "dataset_generator_m1", *arguments],
            cwd=root, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        )
        assert result.returncode == 0, f"{line}\n{result.stdout}\n{result.stderr}"

    data = yaml.safe_load((root / "dataset/data.yaml").read_text(encoding="utf-8"))
    assert data == {"path": ".", "train": "images/train", "val": "images/val", "names": {0: "badge"}}
    counts = json.loads((root / "dataset/export.json").read_text(encoding="utf-8"))["split_counts"]
    assert sum(counts.values()) == 40 and all(counts.values())
    labels = [path.read_text(encoding="utf-8") for path in (root / "dataset/labels").rglob("*.txt")]
    assert len(labels) == 40 and all(text.startswith("0 ") for text in labels)
    assert next((root / "pool/images").iterdir()).name.startswith("badge_")


def test_folders_become_classes_and_assets_are_found_beside_the_composer(tmp_path: Path) -> None:
    root = workspace(
        tmp_path / "signs", "schema_version: 1\nname: signs\nclasses: [stop, go]\n", ("go/a.png", "stop/a.png", "stop/b.png")
    )
    # The working directory is the repository, whose own foregrounds folder comes first.
    document = default_composer(str(root / "badge.yaml"), destination=root / "dataset.yaml")
    assert document["family"] == "badge.yaml"
    document["inline"]["assets"] = {"backgrounds": {"paths": ["backgrounds"]}, "foregrounds": {"paths": [str(root / "foregrounds")]}}
    catalog = build_asset_catalog(load_profile(save_composer(document, root / "dataset.yaml")))
    assert catalog.class_names == ("stop", "go")
    assert catalog.quality.class_counts == {"go": 1, "stop": 2}


def test_relative_assets_fall_back_to_the_composer_folder(tmp_path: Path, monkeypatch) -> None:
    root = workspace(tmp_path / "project")
    config = save_composer(default_composer(str(root / "badge.yaml"), destination=root / "dataset.yaml"), root / "dataset.yaml")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert len(build_asset_catalog(load_profile(config)).backgrounds) == 3
    copied = copy_composer(config, elsewhere / "copy" / "dataset.yaml")
    assert load_profile(copied).family.name == "badge"
    assert "background_recipes" not in yaml.safe_load(copied.read_text(encoding="utf-8")).get("inline", {})


@pytest.mark.parametrize(
    ("family", "message"),
    [
        (FAMILY.replace("name: badge", "name: landing"), "belongs to a built-in family"),
        (FAMILY + "colour: red\n", "Invalid family file"),
        (FAMILY.replace("[badge]", "[]"), "non-empty"),
    ],
)
def test_family_file_mistakes_are_explained(tmp_path: Path, family: str, message: str) -> None:
    root = workspace(tmp_path / "project", family)
    with pytest.raises(ValueError, match=message):
        default_composer(str(root / "badge.yaml"))


def test_missing_family_and_undeclared_class_are_explained(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="path of your own family YAML file"):
        default_composer("sign")
    root = workspace(tmp_path / "project", artwork=("badge.png", "other.png"))
    monkeypatch.chdir(root)
    config = save_composer(default_composer("badge.yaml"), root / "dataset.yaml")
    with pytest.raises(ValueError, match="undeclared class other; declared classes: badge"):
        build_asset_catalog(load_profile(config))


def test_only_subjects_tied_to_shipped_artwork_name_a_family() -> None:
    restricted = {
        item["id"].partition("/")[0] for item in list_profiles()["profiles"] if item["compatible_families"]
    }
    assert restricted == {f"builtin:{subject}" for subject in ("family", "run", "assets", "sampling")}


def test_example_recipes_match_the_packaged_recipes() -> None:
    packaged = ROOT / "src/dataset_generator_m1/profiles/builtin/background_recipes/standard/recipes.yaml"
    assert packaged.read_text(encoding="utf-8") == (ROOT / "examples/configs/background_recipes.yaml").read_text(encoding="utf-8")
