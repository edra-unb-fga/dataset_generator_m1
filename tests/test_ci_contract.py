from pathlib import Path
import tomllib
import yaml


ROOT = Path(__file__).parents[1]


def test_supported_python_range_and_fast_matrix_are_aligned() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    assert project["project"]["requires-python"] == ">=3.13"
    assert 'python-version: ["3.13", "3.14"]' in workflow
    assert 'python-version: ["3.10"' not in workflow
    assert "cancel-in-progress: true" in workflow
    assert "matrix.python-version == '3.14'" in workflow
    assert "uv build --quiet" in workflow
    assert "GUIDE_PYTHON=" in workflow


def test_full_cli_workflow_is_opt_in_and_covers_both_families() -> None:
    workflow = (ROOT / ".github/workflows/full-cli.yml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(workflow)
    assert "jobs" in parsed

    assert "workflow_dispatch:" in workflow
    assert "types: [labeled, synchronize, reopened]" in workflow
    assert "ci:full" in workflow
    assert "contains(github.event.pull_request.labels.*.name, 'ci:full')" in workflow
    assert "cancel-in-progress: true" in workflow
    assert 'python-version: "3.14"' in workflow
    assert workflow.count("--num-images 10") == 3
    assert "configure --family landing-pad" in workflow
    assert workflow.count("--workers 2") >= 2
    assert workflow.count("--qa-samples 3") == 3
    assert "landing-ci.yaml" in workflow
    assert "manometro-ci.yaml" in workflow
    assert workflow.count("run status") == 3
    assert workflow.count("run inspect") == 4
    assert workflow.count("-m dataset_generator_m1 export ") == 8
    assert workflow.count("--task detection") == 4
    assert workflow.count("--task segmentation") == 4
    assert "landing-pad_occlusion.yaml" in workflow
    assert "surface-analysis" in workflow
    assert "Verify segmentation export evidence" in workflow
    assert "report[\"fidelity\"][\"instances\"] > 0" in workflow
    assert "retention-days: 7" in workflow
    assert "outputs/ci/**/images/**" not in workflow


def test_full_cli_workflow_follows_the_readme_commands() -> None:
    workflow = (ROOT / ".github/workflows/full-cli.yml").read_text(encoding="utf-8")
    prefix = "uv run python -m dataset_generator_m1 "
    commands = [
        line.removeprefix(prefix).split()[0]
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith(prefix) and "outputs/landing-expA" in line
        and line.removeprefix(prefix).split()[0] in {"preflight", "generate", "export"}
    ]
    assert commands == ["preflight", "generate", "generate", "export", "export", "export"]
    assert "outputs-readme.sh" in workflow


def test_windows_validation_uses_latest_supported_python() -> None:
    workflow = (ROOT / ".github/workflows/windows-full.yml").read_text(encoding="utf-8")
    assert 'python-version: "3.14"' in workflow
    steps=yaml.safe_load(workflow)['jobs']['full']['steps']
    surface=next(step['run'] for step in steps if step.get('name')=='Shared surface and occlusion public CLI correctness')
    assert '\n' not in surface.strip(), 'Folded PowerShell step must remain one command'
    assert '--output-dir outputs/windows-surface-pool' in surface


def test_pr_template_records_full_cli_decision() -> None:
    template = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
    assert "ci:full" in template
    assert "Full CLI validation" in template
