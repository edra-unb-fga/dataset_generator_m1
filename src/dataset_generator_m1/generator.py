from __future__ import annotations

import os
import json
import shutil
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

import numpy as np

from .annotation_evidence import encode_mask_evidence, polygonize_coverage
from .decoded_cache import cache_stats
from .assets import AssetCatalog, build_asset_catalog
from .backgrounds import BackgroundSynthesisError, BackgroundSynthesizer
from .execution import resolve_worker_count, plan_execution, execution_scope, initialize_worker
from .models import ResolvedProfile
from .ownership import CoordinatorLease
from .preflight import PreflightRequest, require_warning_receipt, run_preflight
from .performance import DEFAULT_OBSERVATION_PATH, append_production_observation
from .resource_monitor import ProcessTreeMonitor
from .run_control import RunController, TerminalControlAdapter
from .runstore import RunStore
from .scene import ScenePlanner, SceneRejected, SceneRenderer, derive_seed
from .telemetry import DisplayMode, MetricsAggregator, RunReporter, StageTimer

if TYPE_CHECKING:
    from .preparation import PreparedGeneration


@dataclass(frozen=True)
class GenerationOptions:
    display: DisplayMode = "auto"
    output_format: str = "human"
    workers: int | str | None = None
    resume: bool = False
    qa_samples: int | None = None
    invocation: tuple[str, ...] = ()
    # Deprecated input. Only PreparedGeneration can authorize preflight reuse.
    preflight_result: dict[str, Any] | None = None
    receipt_path: Path | None = None
    prepared: "PreparedGeneration | None" = None


def _annotation_record(annotation: Any) -> dict[str, Any]:
    return {
        "instance_id": annotation.instance_id,
        "class_id": annotation.class_id,
        "class_name": annotation.class_name,
        "bbox": list(annotation.bbox),
        "normalized_bbox": list(annotation.normalized_bbox),
        "visible_bbox_fraction": annotation.visible_bbox_fraction,
        "visible_support_fraction": annotation.visible_support_fraction,
        "source_asset": annotation.source_asset,
        "source_content_hash": annotation.source_content_hash,
        "source_group": annotation.source_group,
        "asset_to_scene": annotation.asset_to_scene.tolist(),
        "asset_to_output": annotation.asset_to_output.tolist(),
        "object_attempt": annotation.object_attempt,
        "sampled_scale": annotation.sampled_scale,
        "sampled_rotation_degrees": annotation.sampled_rotation_degrees,
        "requested_objects": annotation.requested_objects,
        "region": annotation.region,
    }


def _produce_slot(
    resolved: ResolvedProfile,
    catalog: AssetCatalog,
    slot: int,
    starting_attempt: int,
    coordinator_pid: int,
) -> dict[str, Any]:
    """Render one deterministic slot without performing terminal or pool writes."""
    planner = ScenePlanner(resolved, catalog)
    renderer = SceneRenderer(resolved)
    synthesizer = BackgroundSynthesizer(
        catalog,
        resolved.recipes,
        resolved.profile.assets.backgrounds.group_weights,
        resolved.profile.assets.backgrounds.asset_weights,
    )
    rejections: list[dict[str, Any]] = []
    for candidate_attempt in range(starting_attempt, resolved.profile.run.max_candidate_attempts):
        timings: dict[str, int] = {}
        plan = None
        failure_stage = "planner"
        try:
            with StageTimer(timings, "scene_plan"):
                plan = planner.plan(slot, candidate_attempt)
            with StageTimer(timings, "background_synthesis"):
                failure_stage = "background_synthesis"
                background_rng = np.random.default_rng(
                    derive_seed(resolved.profile.run.seed, slot, candidate_attempt, "background-synthesis")
                )
                background = synthesizer.synthesize(plan.recipe_id, plan.canvas_size, background_rng)
            with StageTimer(timings, "scene_render"):
                failure_stage = "renderer"
                rendered = renderer.render(plan, background)
            timings.update({f"render.{name}": value for name, value in rendered.exclusive_timings_ns.items()})
            with StageTimer(timings, "mask_encode"):
                mask_evidence = encode_mask_evidence(
                    rendered.full_coverages,
                    rendered.visible_coverages,
                    (annotation.instance_id for annotation in rendered.annotations),
                    image_size=resolved.profile.output.image_size,
                    alpha_threshold=resolved.family.annotation.alpha_threshold,
                )
            with StageTimer(timings, "mask_polygonization"):
                segmentation_instances = []
                for annotation, full, visible in zip(
                    rendered.annotations, rendered.full_coverages, rendered.visible_coverages
                ):
                    semantics = {}
                    full_projection = polygonize_coverage(full, alpha_threshold=resolved.family.annotation.alpha_threshold)
                    visible_projection = (
                        full_projection if np.array_equal(full, visible)
                        else polygonize_coverage(visible, alpha_threshold=resolved.family.annotation.alpha_threshold)
                    )
                    for name, projection in (("full", full_projection), ("visible", visible_projection)):
                        semantics[name] = {
                            "iou": projection.iou,
                            "area_error": projection.area_error,
                            "points": len(projection.polygon),
                            "components": projection.components,
                            "holes": projection.holes,
                            "status": projection.status,
                            "warnings": list(projection.warnings),
                        }
                    segmentation_instances.append(
                        {"instance_id": annotation.instance_id, "semantics": semantics}
                    )
            return {
                "accepted": True,
                "image": rendered.image,
                "mask_archive": mask_evidence.archive_bytes,
                "rejections": rejections,
                "record": {
                    "schema_version": 2,
                    "slot": slot,
                    "candidate_attempt": candidate_attempt,
                    "geometry_signature": plan.geometry_signature(),
                    "intentional_negative": plan.intentional_negative,
                    "attempted_instances": plan.attempted_instances,
                    "retained_instances": len(rendered.annotations),
                    "camera_rect": list(plan.camera_rect),
                    "scene_to_output": plan.scene_to_output.tolist(),
                    "perspective_quad": plan.perspective_quad.tolist(),
                    "coverage_fraction": rendered.coverage_fraction,
                    "annotations": [_annotation_record(annotation) for annotation in rendered.annotations],
                    "mask_evidence": mask_evidence.manifest,
                    "segmentation_quality": {
                        "instances": segmentation_instances,
                        "warning_instances": sum(
                            any(value["warnings"] for value in item["semantics"].values())
                            for item in segmentation_instances
                        ),
                    },
                    "rejected_instances": [*plan.planning_rejections, *rendered.rejected_instances],
                    "background": {
                        "recipe_id": background.recipe_id,
                        "recipe_version": background.recipe_version,
                        "graph_hash": background.graph_hash,
                        "sources": list(background.source_assets),
                        "sampled_parameters": background.sampled_parameters,
                        "node_timings_ns": background.node_timings_ns,
                        "qa": background.qa,
                        "warnings": list(background.warnings),
                    },
                    "stage_timings_ns": timings,
                    "appearance_effects": list(rendered.effect_traces),
                    "scene_effects": rendered.scene_effects,
                    "execution": {
                        "worker_pid": os.getpid(),
                        "worker_process": os.getpid() != coordinator_pid,
                        "decoded_cache": cache_stats(),
                    },
                },
            }
        except (SceneRejected, BackgroundSynthesisError) as exc:
            rejection = {
                "schema_version": 1,
                "slot": slot,
                "candidate_attempt": candidate_attempt,
                "reason": type(exc).__name__,
                "message": str(exc),
                "stage_timings_ns": timings,
                "rejection_stage": failure_stage,
                "requested_objects": plan.attempted_instances if plan else None,
                "object_evidence_state": "observed" if plan else "not_reached",
            }
            rejection["object_rejections"] = [
                *(plan.planning_rejections if plan else ()),
                *(exc.rejected_instances if isinstance(exc, SceneRejected) else ()),
            ]
            rejection["unobserved_objects"] = max(0, plan.attempted_instances - len(rejection["object_rejections"])) if plan else None
            if rejection["unobserved_objects"]:
                rejection["object_evidence_state"] = "partial"
            rejections.append(rejection)
    return {"accepted": False, "image": None, "record": None, "rejections": rejections}


def probe_profile(resolved: ResolvedProfile, *, timeout_seconds: float = 60.0) -> list[dict[str, Any]]:
    """Run one disposable warm-up and up to three production-path candidate measurements."""
    with execution_scope(plan_execution(resolved)):
        return _probe_profile(resolved, timeout_seconds=timeout_seconds)


def _probe_profile(resolved: ResolvedProfile, *, timeout_seconds: float) -> list[dict[str, Any]]:
    catalog = build_asset_catalog(resolved)
    coordinator_pid = os.getpid()
    observations: list[dict[str, Any]] = []
    started = perf_counter()
    for probe_index in range(4):
        candidate_started = perf_counter()
        result = _produce_slot(resolved, catalog, probe_index, 0, coordinator_pid)
        duration = perf_counter() - candidate_started
        if probe_index:
            observations.append(
                {
                    "duration_seconds": duration,
                    "accepted": bool(result["accepted"]),
                    "object_count": len(result["record"]["annotations"]) if result["accepted"] else 0,
                    "rejection_count": len(result["rejections"]),
                }
            )
        if perf_counter() - started >= timeout_seconds:
            break
    return observations


def generate_pool(resolved: ResolvedProfile, output_dir: str | Path, options: GenerationOptions | None = None) -> dict[str, Any]:
    options = options or GenerationOptions()
    if options.prepared is not None:
        if options.workers is not None and resolve_worker_count(options.workers, resolved) != options.prepared.workers:
            raise ValueError("Prepared generation was invalidated by a worker change")
        options.prepared.require_compatible(resolved, output_dir, options.prepared.workers)
        workers = options.prepared.workers
        preflight = options.prepared.preflight
        observation_path = options.prepared.observation_path
    else:
        workers = resolve_worker_count(options.workers, resolved)
        preflight = run_preflight(
            PreflightRequest(resolved, Path(output_dir), workers)
        )
        observation_path = DEFAULT_OBSERVATION_PATH
    if preflight["status"] != "valid":
        raise RuntimeError(f"Preflight failed: {preflight['validation_errors']}")
    require_warning_receipt(preflight, options.receipt_path)
    catalog = build_asset_catalog(resolved)
    execution = plan_execution(resolved, workers)
    with execution_scope(execution), CoordinatorLease(output_dir) as lease:
        return _generate_owned_pool(resolved, output_dir, options, workers, preflight, observation_path, catalog, lease)


def _generate_owned_pool(
    resolved: ResolvedProfile, output_dir: str | Path, options: GenerationOptions,
    workers: int, preflight: dict[str, Any], observation_path: Path,
    catalog: AssetCatalog, lease: CoordinatorLease,
) -> dict[str, Any]:
    store = RunStore.open(
        Path(output_dir),
        resolved,
        catalog,
        resume=options.resume,
        invocation=options.invocation,
        preflight=preflight,
    )
    control = RunController.open(store.root, resume=options.resume, lease=lease)
    terminal_control = TerminalControlAdapter(
        store.root,
        enabled=options.output_format == "human" and options.display not in {"quiet", "plain"},
    )
    target = resolved.profile.run.num_images
    if workers < 1:
        raise ValueError("workers must be >= 1")
    metrics = MetricsAggregator(
        target=target,
        configured_recipe_weights=dict(resolved.profile.background_synthesis.recipe_weights),
        configured_foreground_group_weights=dict(resolved.profile.assets.foregrounds.group_weights),
    )
    metrics.set_workload(worker_count=workers, active_workers=0, in_flight=0, queued=target)
    for sample in store.samples:
        metrics.record_sample(sample)
    for rejection in store.rejections:
        metrics.record_rejection(rejection)
    for line in (store.root / "metrics.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            resource = json.loads(line)
            if not isinstance(resource, dict):
                raise ValueError("Pool metrics records must be JSON objects")
            metrics.record_resource(resource)
    metrics.begin_live_measurement()
    reporter = RunReporter(
        options.display,
        resolved.profile.telemetry.refresh_hz,
        target,
        plain_interval_seconds=resolved.profile.telemetry.plain_interval_seconds,
        controls_description=terminal_control.controls_description,
        pool_path=str(store.root),
    )
    resource_monitor = (
        ProcessTreeMonitor(interval_seconds=resolved.profile.telemetry.resource_interval_seconds)
        if resolved.profile.telemetry.resource_sampling == "continuous"
        else None
    )
    reporter.start(metrics)
    terminal_control.start()
    if resource_monitor is not None:
        resource_monitor.set_progress(accepted=metrics.accepted, candidate_attempts=metrics.candidate_attempts)
        resource_monitor.start()
    qa_limit = resolved.profile.report.qa_samples if options.qa_samples is None else options.qa_samples
    status = "complete"
    interrupted = False
    fatal_error: str | None = None
    telemetry_complete = True

    def set_run_state(state: str) -> None:
        metrics.set_run_state(state)
        if resource_monitor is not None:
            resource_monitor.set_run_state(state)

    def drain_resource_samples() -> None:
        if resource_monitor is None:
            return
        for resource in resource_monitor.drain():
            store.append_metric(resource)
            metrics.record_resource(resource)

    def sync_resource_progress() -> None:
        if resource_monitor is not None:
            resource_monitor.set_progress(accepted=metrics.accepted, candidate_attempts=metrics.candidate_attempts)

    def poll_coordinator_services() -> None:
        drain_resource_samples()
        reporter.update(metrics)

    def control_checkpoint() -> bool:
        drain_resource_samples()
        desired = control.read()["desired_state"]
        if desired == "paused":
            set_run_state("draining")
            metrics.set_workload(
                worker_count=workers,
                active_workers=0,
                in_flight=0,
                queued=max(0, target - metrics.accepted),
            )
            reporter.update(metrics, force=True)

        def paused() -> None:
            metrics.begin_pause()
            set_run_state("paused")
            reporter.update(metrics, force=True)

        def continued() -> None:
            metrics.end_pause()
            set_run_state("running")
            reporter.update(metrics, force=True)

        action = control.checkpoint(
            on_pause=paused,
            on_continue=continued,
            on_poll=poll_coordinator_services,
        )
        if action == "stop":
            metrics.end_pause()
            set_run_state("stopping")
            reporter.update(metrics, force=True)
            return False
        return True

    def commit_result(slot: int, result: dict[str, Any]) -> bool:
        nonlocal status, fatal_error
        for rejection in result["rejections"]:
            store.append_rejection(rejection)
            metrics.record_rejection(rejection)
        sync_resource_progress()
        if not result["accepted"]:
            status = "failed"
            fatal_error = f"Slot {slot} exhausted its candidate-attempt budget"
            return False
        committed = store.commit_sample(
            result["record"], result["image"], result["mask_archive"], qa=metrics.accepted < qa_limit
        )
        metrics.record_sample(committed)
        sync_resource_progress()
        drain_resource_samples()
        reporter.update(metrics)
        if shutil.disk_usage(store.root).free < 32 * 1024 * 1024:
            raise RuntimeError("Generation stopped because remaining disk space fell below 32 MiB")
        if resolved.profile.run.max_wall_seconds and metrics.active_elapsed_seconds > resolved.profile.run.max_wall_seconds:
            raise RuntimeError("Configured maximum wall time exceeded")
        if (
            resolved.profile.run.max_rejection_rate is not None
            and metrics.candidate_attempts >= 10
            and sum(metrics.rejection_reasons.values()) / metrics.candidate_attempts > resolved.profile.run.max_rejection_rate
        ):
            raise RuntimeError("Configured maximum rejection rate exceeded")
        return True

    try:
        completed = store.completed_slots()
        slots = [slot for slot in range(target) if slot not in completed]
        coordinator_pid = os.getpid()
        if not control_checkpoint():
            interrupted = True
            status = "interrupted"
            slots = []
        if workers == 1:
            for slot_index, slot in enumerate(slots):
                metrics.set_workload(worker_count=1, active_workers=1, in_flight=1, queued=max(0, len(slots) - slot_index - 1))
                result = _produce_slot(resolved, catalog, slot, store.next_attempt(slot), coordinator_pid)
                if not commit_result(slot, result):
                    break
                if not control_checkpoint():
                    interrupted = True
                    status = "interrupted"
                    break
        else:
            # All admitted slots, including completed Future payloads, remain in
            # active_futures until their ordered commit. This is the hard window.
            execution = plan_execution(resolved, workers)
            window = execution.max_in_flight
            executor = ProcessPoolExecutor(max_workers=workers, initializer=initialize_worker, initargs=(execution,))
            active_futures: dict[Any, int] = {}
            next_slot = 0

            def update_workload() -> None:
                metrics.set_workload(
                    worker_count=workers,
                    active_workers=min(workers, sum(not future.done() for future in active_futures)),
                    in_flight=len(active_futures),
                    queued=len(slots)-next_slot,
                )

            def may_admit() -> bool:
                desired = control.read()["desired_state"]
                if desired != "running":
                    set_run_state("draining")
                    return False
                set_run_state("running")
                return True

            try:
                while active_futures or next_slot < len(slots):
                    # Check before every admission, including refills after a
                    # commit. Pause/stop drains only the already admitted window.
                    while next_slot < len(slots) and len(active_futures) < window and may_admit():
                        slot = slots[next_slot]
                        future = executor.submit(_produce_slot, resolved, catalog, slot,
                                                 store.next_attempt(slot), coordinator_pid)
                        active_futures[future] = slot
                        next_slot += 1
                    update_workload()
                    if not active_futures:
                        if not control_checkpoint():
                            interrupted = True
                            status = "interrupted"
                            break
                        continue
                    future = next(iter(active_futures))
                    while not future.done():
                        wait((future,), timeout=max(0.05, 1.0/resolved.profile.telemetry.refresh_hz))
                        may_admit()
                        poll_coordinator_services()
                    slot = active_futures[future]
                    result = future.result()
                    committed = commit_result(slot, result)
                    del active_futures[future]
                    del future, result
                    if not committed:
                        for pending in active_futures:
                            pending.cancel()
                        break
                    update_workload()
                    poll_coordinator_services()
                    # Enter the blocking pause checkpoint only after draining.
                    if not active_futures and not may_admit():
                        if not control_checkpoint():
                            interrupted = True
                            status = "interrupted"
                            break
            except KeyboardInterrupt:
                interrupted = True
                if status == "complete":
                    status = "interrupted"
                for future in active_futures:
                    future.cancel()
                try:
                    executor.shutdown(wait=True, cancel_futures=True)
                except KeyboardInterrupt:
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise SystemExit(130)
                completed_results = {
                    slot: future.result()
                    for future, slot in active_futures.items()
                    if future.done() and not future.cancelled()
                }
                for slot in sorted(completed_results):
                    if slot not in store.completed_slots():
                        commit_result(slot, completed_results[slot])
            except Exception:
                executor.shutdown(wait=True, cancel_futures=True)
                raise
            else:
                executor.shutdown(wait=True)
    except KeyboardInterrupt:
        interrupted = True
        status = "interrupted"
    except Exception as exc:
        status = "failed"
        fatal_error = f"{type(exc).__name__}: {exc}"
    finally:
        terminal_control.stop()
        metrics.end_pause()
        set_run_state(status)
        metrics.set_workload(worker_count=workers, active_workers=0, in_flight=0, queued=0)
        if resource_monitor is not None:
            if not resource_monitor.stop():
                telemetry_complete = False
                warning = {
                    "schema_version": 1,
                    "metric_type": "resource_monitor_warning",
                    "session_id": resource_monitor.session_id,
                    "run_state": status,
                    "code": "RESOURCE_MONITOR_STOPPING",
                    "message": "Sampler thread did not stop within the bounded shutdown interval.",
                }
                store.append_metric(warning)
                metrics.record_resource(warning)
            drain_resource_samples()
        summary = metrics.summary()
        summary["resource_monitor"]["complete"] = telemetry_complete
        summary.update(
            {
                "schema_version": 1,
                "status": status,
                "interrupted": interrupted,
                "fatal_error": fatal_error,
                "run_id": store.run_id,
                "pool_path": str(store.root),
                "catalog_fingerprint": catalog.fingerprint,
                "contract_hash": store.contract_hash,
                "resume": store.resume_report,
                "worker_count": workers,
                "execution_plan": plan_execution(resolved, workers).as_dict(),
                "preflight": preflight,
                "control": {
                    "state_path": "control.json",
                    "event_log_path": "control-events.jsonl",
                    "paused_seconds": metrics.paused_seconds,
                },
                "catalog_quality": {
                    "exact_duplicate_groups": catalog.quality.exact_duplicate_groups,
                    "perceptual_duplicate_groups": catalog.quality.perceptual_duplicate_groups,
                    "background_group_counts": catalog.quality.background_group_counts,
                    "foreground_group_counts": catalog.quality.foreground_group_counts,
                    "class_counts": catalog.quality.class_counts,
                },
            }
        )
        try:
            observation = append_production_observation(
                observation_path,
                resolved,
                workers=workers,
                summary=summary,
            )
            summary["performance_observation"] = {
                "status": "recorded" if observation else "skipped",
                "path": str(observation_path),
            }
        except Exception as exc:
            summary["performance_observation"] = {
                "status": "ignored-error",
                "message": f"{type(exc).__name__}: {exc}",
            }
        store.write_summary(summary)
        store.write_qa_index()
        reporter.update(metrics, force=True)
        reporter.finish(summary)
        control.finish(status)
    return summary
