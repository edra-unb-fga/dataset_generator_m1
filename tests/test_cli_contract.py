import json
from pathlib import Path

from dataset_generator_m1.cli import main
from dataset_generator_m1.cli import build_parser


def test_validate_command_supports_final_json_output(capsys) -> None:
    exit_code = main(
        [
            "validate",
            "--config",
            "examples/configs/landing_minimal.yaml",
            "--display",
            "quiet",
            "--output-format",
            "json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["status"] == "valid"
    assert payload["family"] == "landing"
    assert payload["catalog"]["backgrounds"] == 82
    assert payload["recipes"] == ["direct", "displaced", "mask_multiband", "palette"]


def test_cli_exposes_integrated_commands(capsys) -> None:
    exit_code = main(["--help"])

    output = capsys.readouterr().out
    assert exit_code == 0
    for command in ("catalog", "configure", "resolve", "preflight", "validate", "preview", "generate", "run", "experiment", "benchmark", "compare", "export"):
        assert command in output


def test_resolve_accepts_override_file_common_options_and_repeated_sets(tmp_path, capsys) -> None:
    overrides = tmp_path / "run-overrides.yaml"
    overrides.write_text("run:\n  num_images: 7\nexecution:\n  workers: 2\n", encoding="utf-8")
    assert main(
        [
            "resolve",
            "--config",
            "examples/configs/landing_minimal.yaml",
            "--overrides",
            str(overrides),
            "--set",
            "run.num_images=9",
            "--set",
            "run.num_images=11",
            "--output-format",
            "json",
        ]
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["profile"]["run"]["num_images"] == 11
    assert payload["profile"]["execution"]["workers"] == 2
    assert Path(overrides).resolve().as_posix() in payload["source_hashes"]


def test_run_status_command_supports_json(tmp_path, capsys) -> None:
    from dataset_generator_m1.run_control import RunController

    RunController.open(tmp_path, resume=False)
    assert main(["run", "status", str(tmp_path), "--output-format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "valid"
    assert payload["actual_state"] == "running"


def test_preflight_command_supports_final_json_output(tmp_path, capsys) -> None:
    exit_code = main(
        [
            "preflight",
            "--config",
            "examples/configs/landing_minimal.yaml",
            "--output-dir",
            str(tmp_path / "pool"),
            "--output-format",
            "json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["status"] == "valid"
    assert payload["runtime"]["upper_seconds"] > payload["runtime"]["lower_seconds"]
    assert payload["required_acknowledgements"] == []


def test_catalog_and_resolve_expose_profile_provenance(capsys) -> None:
    assert main(["catalog", "list", "--output-format", "json"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert any(item["id"] == "builtin:appearance/realistic-heavy" for item in listing["profiles"])

    assert main(["resolve", "--config", "examples/configs/landing_minimal.yaml", "--output-format", "json"]) == 0
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["profile"]["schema_version"] == 2
    assert resolved["reference_graph"]["appearance"]["preset"]["reference"] == "builtin:appearance/realistic-heavy"


def test_realistic_heavy_is_the_shipped_default() -> None:
    from dataset_generator_m1.config import load_profile

    default = load_profile("examples/configs/landing_minimal.yaml")
    metadata_ids = {item["id"] for item in default.profile_metadata}

    assert "builtin:appearance/realistic-heavy" in metadata_ids
    assert any(spec.id == "realistic-final-weather" for spec in default.profile.appearance.final)


def test_export_cli_exposes_segmentation_task_and_mask_semantics() -> None:
    args = build_parser().parse_args(
        [
            "export",
            "--pool",
            "pool",
            "--task",
            "segmentation",
            "--mask-semantics",
            "full",
            "--output-dir",
            "export",
        ]
    )

    assert args.task == "segmentation"
    assert args.mask_semantics == "full"


def test_asset_disjoint_analyze_only_does_not_require_output_directory() -> None:
    args = build_parser().parse_args(
        [
            "export",
            "--pool",
            "pool",
            "--strategy",
            "asset-disjoint",
            "--analyze-only",
            "--output-format",
            "json",
        ]
    )

    assert args.analyze_only is True
    assert args.output_dir is None


def test_human_catalog_keeps_profile_ids_copyable_on_narrow_terminal(monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "35")
    assert main(["catalog", "list", "--display", "plain"]) == 0
    output = capsys.readouterr().out
    assert "builtin:appearance/realistic-heavy" in output
    assert "builtin:appearance/camera-balanced" in output


def test_human_run_status_explains_pending_pause(tmp_path, capsys):
    from dataset_generator_m1.run_control import RunController, request_run_action

    RunController.open(tmp_path, resume=False)
    request_run_action(tmp_path, "pause")
    assert main(["run", "status", str(tmp_path), "--display", "plain"]) == 0
    output = capsys.readouterr().out
    assert "draining" in output
    assert "running" in output
    assert "paused" in output


def test_human_inspection_reports_actual_findings(tmp_path, capsys):
    assert main(["run", "inspect", str(tmp_path), "--display", "plain"]) == 1
    output = capsys.readouterr().err
    assert "inspection failed" in output
    assert "MISSING_ARTIFACT" in output
    assert "Required artifact is missing" in output


def test_qa_artifacts_follow_resolved_overrides(tmp_path):
    for count in (0, 1):
        pool = tmp_path / str(count)
        assert main(["generate", "--config", "examples/configs/landing_minimal.yaml",
                     "--output-dir", str(pool), "--workers", "1", "--display", "quiet",
                     "--set", "run.num_images=1", "--qa-samples", str(1-count),
                     "--set", f"report.qa_samples={count}"]) == 0
        assert len(list((pool / "qa").glob("*_segmentation.jpg"))) == count
