from __future__ import annotations

import json
import re
import shutil
import sys
import webbrowser
import difflib
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Literal

from rich.columns import Columns
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from .assets import build_asset_catalog
from .catalog import list_profiles, resolved_contract, show_profile
from .config import load_profile, load_yaml_strict, resolve_family_name
from .configurator import (
    appearance_references,
    add_inline_effect,
    copy_composer,
    default_composer,
    effect_catalog,
    save_composer,
    set_inline_values,
    set_subject_reference,
)
from .execution import format_execution_plan, resolve_worker_count
from .families import family_names
from .exporter import EmptySplitError, ExportOptions, export_pools, parse_splits
from .generator import GenerationOptions, generate_pool, probe_profile
from .inspection import inspect_pool
from .ownership import coordinator_ownership
from .preflight import confirm_preflight, format_runtime
from .preparation import PreparationRequest, prepare_generation
from .runstore import require_resumable


Stage = Literal["readiness", "selection", "essentials", "advanced", "review", "confirm", "running", "results", "cancelled", "done", "preflight"]


@dataclass(frozen=True)
class GuidedSession:
    stage: Stage = "readiness"

    def advance(self, action: str) -> "GuidedSession":
        if action == "cancel":
            return GuidedSession("cancelled")
        transitions: dict[tuple[Stage, str], Stage] = {
            ("readiness", "ready"): "selection",
            ("selection", "select"): "essentials",
            ("essentials", "edit"): "advanced",
            ("advanced", "review"): "review",
            ("review", "prepared"): "confirm",
            ("confirm", "decline"): "cancelled",
            ("confirm", "confirm"): "running",
            ("running", "complete"): "results",
            ("results", "exit"): "done",
            ("running", "back"): "preflight",
            ("advanced", "back"): "essentials",
            ("review", "back"): "advanced",
            ("confirm", "back"): "review",
        }
        target = transitions.get((self.stage, action))
        if target is None:
            raise ValueError(f"Action {action!r} is not valid from guided stage {self.stage!r}")
        return GuidedSession(target)


def choose_live_mode(interactive: bool, width: int, height: int) -> str:
    if not interactive:
        return "plain"
    return "full" if width >= 100 and height >= 30 else "live"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "run"


def _choose_index(prompt: str, count: int, console: Console, ask: Callable[..., str]) -> int:
    while True:
        value = ask(prompt, default="1")
        try:
            selected = int(value) - 1
            if selected in range(count):
                return selected
        except ValueError:
            pass
        console.print(f"Enter a number from 1 to {count}.", style="yellow")


def suggest_output_dir(root: str | Path, composer_name: str, *, timestamp: str | None = None) -> Path:
    base = Path(root) / "outputs" / "runs" / _slug(composer_name)
    stamp = timestamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = base / stamp
    suffix = 2
    while candidate.exists():
        candidate = base / f"{stamp}-{suffix:02d}"
        suffix += 1
    return candidate


def discover_composers(root: str | Path = ".") -> dict[str, list[dict[str, Any]]]:
    root = Path(root).resolve()
    result: dict[str, list[dict[str, Any]]] = {"managed": [], "examples": [], "invalid": []}
    groups = (("managed", root / "configs"), ("examples", root / "examples" / "configs"))
    for kind, directory in groups:
        for path in sorted(directory.glob("*.yaml")):
            try:
                resolved = load_profile(path)
            except Exception as exc:
                if kind == "managed":
                    result["invalid"].append({"name": path.stem, "path": path, "error": str(exc)})
                continue
            result[kind].append(
                {
                    "name": path.stem,
                    "path": path,
                    "family": resolved.profile.family,
                    "contract_hash": resolved.contract_hash,
                }
            )
    return result


def discover_incomplete_runs(root: str | Path = ".") -> list[dict[str, Any]]:
    root_path = Path(root).resolve()
    runs: list[dict[str, Any]] = []
    for control_path in sorted((root_path / "outputs" / "runs").glob("**/control.json"), reverse=True):
        try:
            control = json.loads(control_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(control, dict):
            continue
        if control.get("actual_state") in {"running", "draining", "paused", "stopping", "interrupted", "failed"}:
            config_path: Path | None = None
            try:
                invocation = json.loads((control_path.parent / "run.json").read_text(encoding="utf-8")).get("invocation", [])
                if "--config" in invocation:
                    raw = Path(str(invocation[invocation.index("--config") + 1]))
                    candidate = raw if raw.is_absolute() else root_path / "configs" / raw.name
                    if candidate.is_file():
                        config_path = candidate.resolve()
            except (IndexError, OSError, ValueError, AttributeError, TypeError):
                pass
            ownership = coordinator_ownership(control_path.parent)
            compatible = False
            if config_path is not None:
                try:
                    manifest = json.loads((control_path.parent / "run.json").read_text(encoding="utf-8"))
                    candidate_profile = load_profile(config_path)
                    require_resumable(manifest, candidate_profile, build_asset_catalog(candidate_profile))
                    compatible = True
                except (OSError, ValueError, AttributeError, TypeError, KeyError):
                    pass
            runs.append(
                {
                    "path": control_path.parent,
                    "state": control.get("actual_state"),
                    "resumable": compatible and ownership["state"] not in {"active", "uncertain"},
                    "ownership": ownership,
                    "config_path": config_path,
                }
            )
    return runs[:10]


def profile_help(reference: str, composer: str | Path | None = None) -> str:
    details = show_profile(reference, composer=composer)
    metadata = details["metadata"]
    header = (
        f"**Profile:** `{metadata.get('id', reference)}`  \n"
        f"**Status:** {metadata.get('status', 'local')}  \n"
        f"**Performance risk:** {metadata.get('performance_risk', 'unknown')}  \n"
        f"**Evidence:** {', '.join(metadata.get('evidence', [])) or 'none recorded'}\n\n"
    )
    documentation = details.get("documentation")
    if documentation:
        return header + str(documentation)
    return header + "No tracked README is available."


def _terminal_height(console: Console) -> int:
    return int(getattr(console.size, "height", 24))


def _readiness(console: Console, root: Path) -> None:
    incomplete = discover_incomplete_runs(root)
    table = Table(title="Environment and run readiness", expand=True)
    table.add_column("Check")
    table.add_column("Result")
    table.add_row("Python", sys.version.split()[0])
    table.add_row("Managed composers", str(len(discover_composers(root)["managed"])))
    table.add_row("Incomplete runs", str(len(incomplete)))
    table.add_row("Interactive controls", "available" if sys.stdin.isatty() else "external commands only")
    console.print(table)
    if incomplete:
        console.print(Panel("\n".join(f"{item['state']}: {item['path']}" for item in incomplete), title="Recent resumable/incomplete runs"))


def _copy_example(path: Path, root: Path) -> Path:
    destination = root / "configs" / path.name
    suffix = 2
    while destination.exists():
        destination = root / "configs" / f"{path.stem}-{suffix:02d}{path.suffix}"
        suffix += 1
    return copy_composer(path, destination)


def _select_config(root: Path, provided: str | Path | None, console: Console, ask: Callable[..., str]) -> Path:
    if provided:
        path = Path(provided).resolve()
        load_profile(path)
        return path
    discovery = discover_composers(root)
    choices = [*discovery["managed"], *discovery["examples"]]
    if not choices:
        while True:
            family = ask(f"No composers found. Create one for {', '.join(family_names())}, or your own family YAML file", default="landing")
            path = root / "configs" / f"{Path(family).stem}.yaml"
            try:
                return save_composer(default_composer(family, destination=path), path)
            except (ValueError, FileNotFoundError) as exc:
                console.print(str(exc))
    table = Table(title="Saved composers and shipped examples", expand=True)
    table.add_column("#")
    table.add_column("Kind")
    table.add_column("Name")
    table.add_column("Family")
    for index, item in enumerate(choices, 1):
        table.add_row(str(index), "saved" if item in discovery["managed"] else "example", item["name"], item["family"])
    console.print(table)
    if discovery["invalid"]:
        console.print(Panel("\n".join(f"{item['name']}: {item['error']}" for item in discovery["invalid"]), title="Invalid managed files", border_style="yellow"))
    selected = _choose_index("Composer number", len(choices), console, ask)
    item = choices[selected]
    return item["path"]


def _appearance_id(resolved: Any) -> str:
    return next((item["id"] for item in resolved.profile_metadata if item.get("subject") == "appearance"), "inline/local")


def _essentials_panel(config: Path, output_dir: Path) -> Panel:
    resolved = load_profile(config)
    profile = resolved.profile
    text = (
        f"Family: [bold]{profile.family}[/bold]\n"
        f"Images: {profile.run.num_images}\n"
        f"Appearance: {_appearance_id(resolved)}\n"
        f"Scene: {resolved.reference_graph['scene']['reference']}\n"
        f"Dimensions: {profile.output.image_size[0]} × {profile.output.image_size[1]}\n"
        f"Workers: {resolve_worker_count(None, resolved)}\n"
        f"Destination: {output_dir}\n"
        "Warnings, disk use, and Estimated time remaining: calculated during full preflight"
    )
    return Panel(text, title="Run essentials", border_style="cyan")


def _edit_composer(config: Path, output_dir: Path, console: Console, ask: Callable[..., str], confirm: Callable[..., bool]) -> tuple[Path, Path]:
    document = load_yaml_strict(config)
    original = json.dumps(document, sort_keys=True, indent=2)
    resolved = load_profile(config)
    console.print(_essentials_panel(config, output_dir))
    if confirm("Edit essentials?", default=False):
        document = set_inline_values(
            document,
            "run",
            {
                "num_images": _ask_integer("Number of images", resolved.profile.run.num_images, console, ask, minimum=1),
                "seed": _ask_integer("Seed", resolved.profile.run.seed, console, ask),
            },
        )
        workers = _ask_integer("Workers (auto or integer)", resolved.profile.execution.workers, console, ask, minimum=1, auto=True)
        document = set_inline_values(document, "execution", {"workers": workers})
        width = _ask_integer("Width", resolved.profile.output.image_size[0], console, ask, minimum=1)
        height = _ask_integer("Height", resolved.profile.output.image_size[1], console, ask, minimum=1)
        document = set_inline_values(document, "output", {"image_size": [width, height]})
        destination = ask("Run destination", default=str(output_dir))
        output_dir = Path(destination)
    if confirm("Open Advanced settings?", default=False):
        document = _advanced_editor(document, config, console, ask)
    revised = json.dumps(document, sort_keys=True, indent=2)
    if revised != original:
        console.print(Panel("\n".join(difflib.unified_diff(original.splitlines(), revised.splitlines(), fromfile="saved", tofile="staged", lineterm="")), title="Staged changes — not saved yet"))
        if not confirm("Save these composer changes?", default=False):
            raise GuidedCancelled("unsaved-edits")
        save_composer(document, config)
    return config, output_dir


class GuidedCancelled(Exception):
    pass


def _ask_integer(label, default, console, ask, *, minimum=None, auto=False):
    while True:
        raw = ask(label + " (cancel to exit)", default=str(default))
        if raw in {"cancel", "back"}:
            raise GuidedCancelled("editing")
        if auto and raw == "auto":
            return raw
        try:
            value = int(raw)
            if minimum is not None and value < minimum:
                raise ValueError()
            return value
        except ValueError:
            console.print(f"Enter an integer{f' >= {minimum}' if minimum is not None else ''}, or cancel.")


def _advanced_editor(document: dict[str, Any], config: Path, console: Console, ask: Callable[..., str]) -> dict[str, Any]:
    while True:
        action = ask("Advanced: coherent, appearance, subject, values, effect, help, back, cancel or done", choices=["coherent", "appearance", "subject", "values", "effect", "help", "back", "cancel", "done"], default="done")
        if action == "cancel":
            raise GuidedCancelled("advanced")
        if action == "back":
            return document
        if action == "done":
            return document
        if action == "coherent":
            console.print("Experimental coherent candidate: shared varied shadows, surface wear, and occasional grain. Existing inline overrides still apply.")
            use = ask("Select both experimental coherent profiles?", choices=["yes", "no"], default="no")
            if use == "yes":
                document = set_subject_reference(document, "scene", "builtin:scene/coherent-varied")
                document.setdefault("appearance", {})["preset"] = (
                    "builtin:appearance/coherent-varied-manometro"
                    if resolve_family_name(document["family"], config) == "manometro"
                    else "builtin:appearance/coherent-varied"
                )
        elif action == "appearance":
            choices = appearance_references(config)
            for index, reference in enumerate(choices, 1):
                console.print(f"{index}. {reference}")
            selected = _choose_index("Appearance number", len(choices), console, ask)
            document.setdefault("appearance", {})["preset"] = choices[selected]
            console.print(Markdown(profile_help(choices[selected], config)))
        elif action == "help":
            reference = ask("Profile ID", default="builtin:appearance/realistic-heavy")
            console.print(Markdown(profile_help(reference, config)))
        elif action == "subject":
            subjects = ["run", "assets", "output", "sampling", "scene", "background_recipes", "background_mixing", "execution", "telemetry", "reporting"]
            subject = ask("Subject", choices=subjects, default="sampling")
            profiles = [item for item in list_profiles(config)["profiles"] if item["subject"] == subject]
            console.print("\n".join(item["id"] for item in profiles) or "No catalog entries")
            reference = ask("Profile ID or YAML path", default=str(document[subject]))
            console.print(Markdown(profile_help(reference, config)))
            document = set_subject_reference(document, subject, reference)
        elif action == "values":
            subject = ask("Inline subject", choices=["sampling", "scene", "execution", "output", "run", "telemetry", "reporting"], default="execution")
            from .models import ComposerInline
            console.print_json(data=ComposerInline.model_json_schema())
            while True:
                raw = ask(f"Typed {subject} JSON values, or back", default="{}")
                if raw == "back":
                    break
                try:
                    values = json.loads(raw)
                    if not isinstance(values, dict):
                        raise ValueError("Expected a JSON object")
                    document = set_inline_values(document, subject, values)
                    break
                except ValueError as exc:
                    console.print(f"Invalid typed values; saved composer unchanged: {exc}")
        elif action == "effect":
            docs = effect_catalog()["effects"]
            stage = ask("Stage", choices=["background", "foreground", "final"], default="final")
            available = [name for name in sorted(docs) if stage in docs[name]["stages"]]
            for index, name in enumerate(available, 1):
                console.print(f"{index}. {name}: {docs[name]['summary']}")
            effect_type = available[_choose_index("Effect number", len(available), console, ask)]
            documentation = docs[effect_type].get("documentation", effect_catalog()["documentation"])
            console.print(Panel(f"{docs[effect_type]['summary']}\nDocumentation: {documentation}", title=effect_type))
            document = add_inline_effect(
                document,
                stage=stage,
                effect_type=effect_type,
                effect_id=ask("Stable effect ID", default=f"custom-{stage}-{effect_type.lower()}"),
                probability=float(ask("Probability", default="1.0")),
                params=json.loads(ask("Parameters as JSON", default="{}")),
            )


def _review_panel(config: Path, output_dir: Path) -> Group:
    resolved = load_profile(config)
    contract = resolved_contract(config)
    references = Table(title="Resolved contract", expand=True)
    references.add_column("Subject")
    references.add_column("Reference")
    for subject, node in resolved.reference_graph.items():
        if subject == "appearance":
            choice = node.get("preset", {}).get("reference", "inline/local")
        else:
            choice = node.get("reference", "inline")
        references.add_row(subject, str(choice))
    return Group(_essentials_panel(config, output_dir), references, Panel(contract["contract_hash"], title="Immutable contract hash"))


def _preflight_panel(preflight: dict[str, Any]) -> Panel:
    runtime = preflight["runtime"]
    warnings = "\n".join(f"• {item['code']} ({item['severity']})" for item in preflight["warnings"]) or "none"
    return Panel(
        f"Estimated time remaining: {format_runtime(runtime)}\n"
        f"{format_execution_plan(preflight['execution_plan'])}\n"
        f"Disk estimate: {preflight['disk']['estimated_output_bytes']:,} bytes\nWarnings:\n{warnings}",
        title="Full preflight",
        border_style="yellow" if preflight["warnings"] else "green",
    )


def render_results_dashboard(summary: dict[str, Any], inspection: dict[str, Any]) -> Group:
    output = Path(summary["pool_path"])
    quality = Panel(
        f"Inspection: {inspection['status']}\nQA gallery: {output / 'qa' / 'index.html'}\nFindings: {len(inspection['findings'])}",
        title="Quality and QA",
    )
    performance = Panel(
        f"Active time: {summary['elapsed_seconds']:.2f}s\nPaused: {summary['paused_seconds']:.2f}s\n"
        f"Throughput: {summary['throughput_images_per_second']:.2f} images/s\nObservation: {summary.get('performance_observation', {}).get('status', 'unknown')}",
        title="Performance",
    )
    audit = Panel(
        f"Pool: {output}\nManifest: {output / 'run.json'}\nSummary: {output / 'summary.json'}\nControl log: {output / 'control-events.jsonl'}",
        title="Audit evidence",
    )
    return Group(Panel(f"{summary['status']} — {summary['accepted_samples']}/{summary['target_samples']} samples", title="Run results"), Columns([quality, performance], expand=True), audit)


def _non_tty_message(config: str | Path | None) -> str:
    chosen = str(config or "examples/configs/landing_minimal.yaml")
    return (
        "`start` is interactive-only and no terminal was detected. Use the atomic commands instead:\n"
        f"  configure --family landing --output configs/my-landing.yaml\n"
        f"  resolve --config {chosen}\n"
        f"  preflight --config {chosen} --output-dir outputs/runs/my-run\n"
        f"  generate --config {chosen} --output-dir outputs/runs/my-run"
    )


def run_guided_start(
    config: str | Path | None = None,
    *,
    root: str | Path = ".",
    console: Console | None = None,
    ask: Callable[..., str] = Prompt.ask,
    confirm: Callable[..., bool] = Confirm.ask,
    interactive: bool | None = None,
) -> dict[str, Any]:
    console = console or Console()
    # Production derives this solely from the actual console and stdin.  Tests
    # may inject the seam to exercise the guided state machine without
    # weakening the CLI's non-TTY refusal.
    is_interactive = console.is_interactive and sys.stdin.isatty() if interactive is None else interactive
    if not is_interactive:
        raise RuntimeError(_non_tty_message(config))
    root = Path(root).resolve()
    session = GuidedSession()
    _readiness(console, root)
    session = session.advance("ready")
    resumable = [item for item in discover_incomplete_runs(root) if item["resumable"]]
    resume_item: dict[str, Any] | None = None
    if config is None and resumable and ask("Start a new run or resume one?", choices=["new", "resume"], default="new") == "resume":
        for index, item in enumerate(resumable, 1):
            console.print(f"{index}. {item['state']}: {item['path']}")
        selected = _choose_index("Run to resume", len(resumable), console, ask)
        resume_item = resumable[selected]
        chosen = Path(resume_item["config_path"])
    else:
        provided = config
        while True:
            chosen = _select_config(root, provided, console, ask)
            selection_action = ask("Continue with this composer?", choices=["continue", "back", "cancel"], default="continue")
            if selection_action == "cancel":
                return {"schema_version": 1, "status": "cancelled", "stage": "selection"}
            if selection_action == "back":
                provided = None
                _readiness(console, root)
                continue
            break
        if root / "examples" / "configs" in chosen.parents:
            chosen = _copy_example(chosen, root)
            console.print(f"Copied shipped example to managed composer: [bold]{chosen}[/bold]")
    session = session.advance("select")
    output_dir = Path(resume_item["path"]) if resume_item else suggest_output_dir(root, chosen.stem)
    while True:
        if resume_item:
            console.print(Panel(f"Resuming unchanged contract from {output_dir}", title="Resumable run"))
        else:
            try:
                chosen, output_dir = _edit_composer(chosen, output_dir, console, ask, confirm)
            except GuidedCancelled as exc:
                return {"schema_version": 1, "status": "cancelled", "stage": str(exc)}
        session = session.advance("edit") if session.stage == "essentials" else GuidedSession("advanced")
        session = session.advance("review")
        console.print(_review_panel(chosen, output_dir))
        review_action = ask("Prepare this run?", choices=["prepare", "back", "cancel"], default="prepare")
        if review_action == "cancel":
            return {"schema_version": 1, "status": "cancelled", "stage": "review"}
        if review_action == "back":
            session = session.advance("back")
            continue
        break
    resolved = load_profile(chosen)
    workers = resolve_worker_count(None, resolved)
    prepared = prepare_generation(
        PreparationRequest(resolved, output_dir, workers),
        probe_runner=lambda: probe_profile(resolved),
    )
    console.print(_preflight_panel(prepared.preflight))
    session = session.advance("prepared")
    receipt_path: Path | None = None
    required = prepared.preflight["required_acknowledgements"]
    if required:
        if not confirm(f"Acknowledge {', '.join(required)} for this exact run?", default=False):
            return {"schema_version": 1, "status": "cancelled", "stage": "warning-acknowledgement"}
        receipt_path = root / ".cache" / "preflight-receipts" / f"{prepared.preflight['receipt_binding']['hash']}.json"
        confirm_preflight(prepared.preflight, receipt_path)
    if not confirm("Start generation with this exact prepared contract?", default=False):
        return {"schema_version": 1, "status": "cancelled", "stage": "final-confirmation"}
    session = session.advance("confirm")
    display = choose_live_mode(True, console.width, _terminal_height(console))
    summary = generate_pool(
        resolved,
        output_dir,
            GenerationOptions(
            display=display,
            workers=workers,
            prepared=prepared,
            receipt_path=receipt_path,
                invocation=("start", "--config", str(chosen.resolve())),
                resume=resume_item is not None,
        ),
    )
    session = session.advance("complete")
    inspection = inspect_pool(output_dir)
    console.print(render_results_dashboard(summary, inspection))
    actions = ["qa", "inspect", "export-detection", "export-segmentation", "another", "exit"]
    if summary["status"] in {"interrupted", "failed"}:
        actions.insert(3, "resume")
    while True:
        action = ask("Next action", choices=actions, default="exit")
        if action == "qa":
            gallery = (output_dir / "qa" / "index.html").resolve()
            console.print(f"QA gallery: {gallery}")
            if not webbrowser.open(gallery.as_uri()):
                console.print("Could not open a browser; open the gallery path above manually.")
        elif action == "inspect":
            inspection = inspect_pool(output_dir)
            console.print(render_results_dashboard(summary, inspection))
        elif action in {"export-detection", "export-segmentation"}:
            task = action.removeprefix("export-")
            destination = output_dir.with_name(output_dir.name + f"-yolo-{task}")
            export_options = ExportOptions(
                strategy="random",
                splits=parse_splits("train=0.8,val=0.1,test=0.1"),
                preserve_names=False,
                seed=42,
                task=task,
                mask_semantics="family",
            )
            try:
                exported = export_pools([output_dir], destination, export_options)
            except EmptySplitError as exc:
                console.print(str(exc))
                if not confirm("Export with empty splits anyway?", default=False):
                    continue
                exported = export_pools([output_dir], destination, replace(export_options, allow_empty_splits=True))
            counts = exported["split_counts"]
            count_text = ", ".join(f"{name}: {count}" for name, count in counts.items())
            empty = [name for name, count in counts.items() if count == 0]
            detail = f"{destination}\nSplit samples: {count_text}"
            if empty:
                detail += f"\nEmpty splits: {', '.join(empty)}. Review split suitability before training."
            console.print(Panel(detail, title=f"YOLO {task} export"))
        elif action == "resume":
            summary = generate_pool(
                resolved,
                output_dir,
                GenerationOptions(display=display, workers=workers, prepared=prepared, receipt_path=receipt_path, resume=True),
            )
            inspection = inspect_pool(output_dir)
            console.print(render_results_dashboard(summary, inspection))
        elif action == "another":
            return run_guided_start(root=root, console=console, ask=ask, confirm=confirm)
        else:
            session = session.advance("exit")
            return {"schema_version": 1, "status": "complete", "stage": session.stage, "summary": summary, "inspection": inspection, "config": str(chosen)}
