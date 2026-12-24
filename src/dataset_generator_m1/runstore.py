from __future__ import annotations

import json
import os
import platform
import subprocess
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import PackageNotFoundError, version
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter_ns
from typing import Any

import cv2
import numpy as np
from PIL import Image

from .assets import AssetCatalog
from .annotation_evidence import decode_mask_evidence, polygonize_coverage
from .models import ResolvedProfile
from .identities import generation_identity, execution_identity
from .execution import plan_execution


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _sanitized_profile(resolved: ResolvedProfile) -> dict[str, Any]:
    profile = resolved.profile.model_dump(mode="json")
    for source_name in ("backgrounds", "foregrounds"):
        source = profile["assets"][source_name]
        source["paths"] = [Path(value).name if Path(value).is_absolute() else value for value in source["paths"]]
        if source.get("catalog_file") and Path(source["catalog_file"]).is_absolute():
            source["catalog_file"] = Path(source["catalog_file"]).name
    partition = profile["assets"].get("partition")
    if partition and Path(partition["manifest_file"]).is_absolute():
        partition["manifest_file"] = Path(partition["manifest_file"]).name
    recipe_file = profile["background_synthesis"]["recipe_file"]
    if Path(recipe_file).is_absolute():
        profile["background_synthesis"]["recipe_file"] = Path(recipe_file).name
    return profile


def _sanitized_invocation(invocation) -> list[str]:
    """Portable evidence never contains caller-local path components."""
    return [
        Path(str(token).replace("\\", "/")).name
        if not str(token).startswith("--") and ("/" in str(token) or "\\" in str(token))
        else str(token)
        for token in invocation
    ]


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(value, indent=2, sort_keys=False))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _append_jsonl(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _atomic_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _state_records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(item.read_text(encoding="utf-8")) for item in sorted(path.glob("*.json"))]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _git_provenance() -> dict[str, Any]:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip())
        return {"commit": commit, "dirty": dirty}
    except Exception:
        return {"commit": None, "dirty": None}


def _draw_overlay(image: np.ndarray, annotations: list[dict[str, Any]]) -> np.ndarray:
    output = image.copy()
    for annotation in annotations:
        x1, y1, x2, y2 = annotation["bbox"]
        cv2.rectangle(output, (x1, y1), (x2, y2), (45, 212, 191), 2)
        cv2.putText(output, annotation["class_name"], (x1, max(15, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (45, 212, 191), 1)
    return output


def _mask_panel(masks: list[np.ndarray]) -> np.ndarray:
    if not masks:
        raise ValueError("QA mask panel requires at least one instance")
    output = np.zeros((*masks[0].shape, 3), dtype=np.uint8)
    colors = ((45, 212, 191), (244, 114, 182), (250, 204, 21), (96, 165, 250))
    for index, mask in enumerate(masks):
        strength = mask.astype(np.float32)[:, :, None] / 255.0
        color = np.asarray(colors[index % len(colors)], dtype=np.float32)
        output = np.maximum(output, np.rint(strength * color).astype(np.uint8))
    return output


def _draw_segmentation_qa(
    image: np.ndarray,
    annotations: list[dict[str, Any]],
    decoded: dict[str, dict[str, np.ndarray]],
    *,
    alpha_threshold: int,
    semantics: str,
) -> np.ndarray:
    overlay = image.copy()
    if not annotations:
        blank = np.zeros_like(image)
        return np.concatenate((overlay, blank, blank, blank), axis=1)
    full = [decoded[item["instance_id"]]["full"] for item in annotations]
    visible = [decoded[item["instance_id"]]["visible"] for item in annotations]
    differences: list[np.ndarray] = []
    for item in annotations:
        coverage = decoded[item["instance_id"]][semantics]
        projection = polygonize_coverage(coverage, alpha_threshold=alpha_threshold)
        points = np.asarray(projection.polygon, dtype=np.int32).reshape((-1, 1, 2))
        cv2.polylines(overlay, [points], True, (244, 114, 182), 2)
        exact = (coverage > alpha_threshold).astype(np.uint8)
        differences.append((np.abs(exact.astype(np.int16) - projection.reconstruction.astype(np.int16)) * 255).astype(np.uint8))
    difference = np.maximum.reduce(differences) if differences else np.zeros(image.shape[:2], dtype=np.uint8)
    heatmap = cv2.applyColorMap(difference, cv2.COLORMAP_INFERNO)
    heatmap = cv2.cvtColor(heatmap, cv2.COLOR_BGR2RGB)
    panel = np.concatenate((overlay, _mask_panel(full), _mask_panel(visible), heatmap), axis=1)
    width = image.shape[1]
    panel = cv2.copyMakeBorder(panel, 36, 0, 0, 0, cv2.BORDER_CONSTANT, value=(17, 24, 39))
    for index, label in enumerate(("image + polygon", "full coverage", "visible coverage", "polygon disagreement")):
        cv2.putText(
            panel,
            label,
            (index * width + 12, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (240, 244, 248),
            1,
            cv2.LINE_AA,
        )
    return panel


_DEPENDENCIES = ("albumentations", "numpy", "opencv-python-headless", "pydantic", "rich", "psutil", "PyYAML", "Pillow")
# Versions that can change pixels, so a resumed pool may mix slightly different images.
_PIXEL_DEPENDENCIES = ("albumentations", "numpy", "opencv-python-headless", "Pillow")


def require_resumable(existing: Any, resolved: ResolvedProfile, catalog: AssetCatalog) -> None:
    """Accept any change that leaves every scene unchanged; refuse all others.

    Slots do not depend on the image count, so a pool may grow. Workers, QA and
    telemetry settings and file locations are outside the generation identity.
    """
    from .renderer_version import RENDERER_SEMANTICS

    if not isinstance(existing, dict) or existing.get("schema_version", 1) != 2:
        raise ValueError("Pool schema v1 remains auditable/exportable but cannot resume as pool schema v2; generate a new pool")
    if existing.get("renderer_semantics") != RENDERER_SEMANTICS:
        raise ValueError("Renderer semantics changed; old pools remain inspectable/exportable. Generate a fresh pool.")
    existing_family = existing.get("family")
    if (
        isinstance(existing_family, dict)
        and existing_family.get("name") == resolved.family.name
        and existing_family.get("classes") != list(resolved.family.classes)
    ):
        raise ValueError(
            f"Family {resolved.family.name} class catalog changed "
            f"({existing_family.get('classes')} -> {list(resolved.family.classes)}); "
            "historical pools remain inspectable and exportable separately, but cannot resume into the new class contract. Generate a fresh pool."
        )
    if existing.get("catalog_fingerprint") != catalog.fingerprint:
        raise ValueError("Cannot resume: the asset catalog fingerprint changed (artwork, backgrounds or their metadata). Generate a fresh pool.")
    if "generation_identity" not in existing:
        if existing.get("contract_hash") != resolved.contract_hash:
            raise ValueError("Resume contract does not match the existing run")
        return
    recorded = int(existing["profile"]["run"]["num_images"])
    run = resolved.profile.run.model_copy(update={"num_images": recorded})
    same_count = resolved.model_copy(update={"profile": resolved.profile.model_copy(update={"run": run})})
    if existing["generation_identity"] != generation_identity(same_count, catalog):
        raise ValueError(
            "Cannot resume: the generation identity changed, so new images would not match the existing ones. "
            "Only the image count, workers, QA and telemetry settings may differ. Generate a fresh pool."
        )
    if resolved.profile.run.num_images < recorded:
        raise ValueError(
            f"Cannot resume with {resolved.profile.run.num_images} images: this pool was created for {recorded}, and a pool can only grow"
        )


@dataclass
class RunStore:
    root: Path
    resolved: ResolvedProfile
    catalog: AssetCatalog
    run_id: str
    label: str
    contract_hash: str
    resume_report: dict[str, Any] | None = field(default=None)

    @classmethod
    def open(
        cls,
        root: Path,
        resolved: ResolvedProfile,
        catalog: AssetCatalog,
        *,
        resume: bool,
        invocation: tuple[str, ...] = (),
        preflight: dict[str, Any] | None = None,
    ) -> "RunStore":
        root = root.resolve()
        run_id = f"{resolved.profile.run.label}-{resolved.contract_hash[:4]}-{catalog.fingerprint[:4]}"
        run_path = root / "run.json"
        if root.exists() and any(item.name != "coordinator.lock" for item in root.iterdir()) and not resume:
            raise ValueError(f"Output directory is not empty; use --resume: {root}")
        if root.exists() and not run_path.is_file() and any(item.name != "coordinator.lock" for item in root.iterdir()):
            raise ValueError("Cannot resume a nonempty pool without run.json")
        root.mkdir(parents=True, exist_ok=True)
        label, contract_hash = resolved.profile.run.label, resolved.contract_hash
        resume_report: dict[str, Any] | None = None
        from .renderer_version import RENDERER_SEMANTICS
        if run_path.exists():
            existing = json.loads(run_path.read_text(encoding="utf-8"))
            require_resumable(existing, resolved, catalog)
            # File names derive from these, so a resumed pool keeps its originals.
            run_id, label, contract_hash = existing["run_id"], existing.get("label", label), existing["contract_hash"]
            recorded = int(existing["profile"]["run"]["num_images"])
            requested = resolved.profile.run.num_images
            dependencies = existing.get("provenance", {}).get("dependencies", {})
            resume_report = {
                "previous_target": recorded,
                "target": requested,
                "software_changes": {
                    name: {"pool": dependencies[name], "current": _package_version(name)}
                    for name in _PIXEL_DEPENDENCIES
                    if name in dependencies and dependencies[name] != _package_version(name)
                },
            }
            if requested > recorded:
                existing["profile"]["run"]["num_images"] = requested
                existing.setdefault("growth", []).append({"from": recorded, "to": requested})
                if "generation_identity" in existing:
                    existing["generation_identity"] = generation_identity(resolved, catalog)
                _atomic_json(run_path, existing)
        else:
            provenance = {
                "generator_version": _package_version("dataset-generator-m1") or "0.1.0",
                "schema_version": 1,
                "python": platform.python_version(),
                "hardware": {
                    "system": platform.system(),
                    "release": platform.release(),
                    "machine": platform.machine(),
                    "processor": platform.processor(),
                    "logical_cpu_count": os.cpu_count(),
                },
                "dependencies": {
                    name: _package_version(name)
                    for name in _DEPENDENCIES
                },
                "git": _git_provenance(),
            }
            _atomic_json(
                run_path,
                {
                    "schema_version": 2,
                    "run_id": run_id,
                    "renderer_semantics": RENDERER_SEMANTICS,
                    "label": resolved.profile.run.label,
                    "tags": list(resolved.profile.run.tags),
                "invocation": _sanitized_invocation(invocation),
                    "contract_hash": resolved.contract_hash,
                    "catalog_fingerprint": catalog.fingerprint,
                    "source_partition": catalog.partition,
                    "generation_identity": generation_identity(resolved, catalog),
                    "execution_identity": execution_identity(plan_execution(resolved, (preflight or {}).get("receipt_binding", {}).get("value", {}).get("workers"))),
                    "profile": _sanitized_profile(resolved),
                    "reference_graph": resolved.reference_graph,
                    "source_hashes": resolved.source_hashes,
                    "profile_metadata": list(resolved.profile_metadata),
                    "applied_overrides": resolved.applied_overrides,
                    "preflight": preflight,
                    "capabilities": {
                        "detection_boxes": True,
                        "full_instance_coverage": True,
                        "visible_instance_coverage": True,
                    },
                    "annotation_policy": resolved.family.annotation.model_dump(mode="json"),
                    "family": resolved.family.model_dump(mode="json"),
                    "recipes": resolved.recipes.model_dump(mode="json"),
                    "provenance": provenance,
                },
            )
        (root / "images").mkdir(exist_ok=True)
        (root / "masks").mkdir(exist_ok=True)
        (root / "qa").mkdir(exist_ok=True)
        (root / "state" / "samples").mkdir(parents=True, exist_ok=True)
        (root / "state" / "rejections").mkdir(parents=True, exist_ok=True)
        for name in ("samples.jsonl", "rejections.jsonl", "metrics.jsonl"):
            (root / name).touch(exist_ok=True)
        sample_state = _state_records(root / "state" / "samples")
        rejection_state = _state_records(root / "state" / "rejections")
        if sample_state:
            _atomic_jsonl(root / "samples.jsonl", sample_state)
        if rejection_state:
            _atomic_jsonl(root / "rejections.jsonl", rejection_state)
        store = cls(root, resolved, catalog, run_id, label, contract_hash)
        if resume_report is not None:
            resume_report["damaged_slots"] = store._discard_damaged_samples()
            store.resume_report = resume_report
        return store

    def _sample_problem(self, record: dict[str, Any]) -> str | None:
        """Read back one committed sample; return why it is unusable, if it is."""
        try:
            with Image.open(self.root / record["image_path"]) as image:
                image.load()
                if image.size != tuple(self.resolved.profile.output.image_size):
                    return "image has the wrong size"
        except FileNotFoundError:
            return "image is missing"
        except Exception as exc:
            return f"image cannot be read: {type(exc).__name__}"
        try:
            evidence = record["mask_evidence"]
            decode_mask_evidence((self.root / evidence["path"]).read_bytes(), evidence)
        except FileNotFoundError:
            return "mask archive is missing"
        except Exception as exc:
            return f"mask archive cannot be read: {type(exc).__name__}"
        return None

    def _discard_damaged_samples(self) -> list[dict[str, Any]]:
        """Forget records whose files are lost, so their deterministic slots run again."""
        samples = self.samples
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as executor:
            problems = list(executor.map(self._sample_problem, samples))
        damaged = [
            {"slot": int(record["slot"]), "problem": problem}
            for record, problem in zip(samples, problems)
            if problem
        ]
        if damaged:
            for item in damaged:
                (self.root / "state" / "samples" / f"{item['slot']:08d}.json").unlink(missing_ok=True)
            _atomic_jsonl(
                self.root / "samples.jsonl",
                [record for record, problem in zip(samples, problems) if not problem],
            )
        return damaged

    @property
    def samples(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.root / "samples.jsonl")

    @property
    def rejections(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.root / "rejections.jsonl")

    def completed_slots(self) -> set[int]:
        return {int(record["slot"]) for record in self.samples}

    def next_attempt(self, slot: int) -> int:
        attempts = [int(record["candidate_attempt"]) for record in self.rejections if int(record["slot"]) == slot]
        return max(attempts, default=-1) + 1

    def sample_identity(self, slot: int) -> tuple[str, str]:
        suffix = __import__("hashlib").sha256(f"{self.run_id}:{slot}".encode("utf-8")).hexdigest()[:8]
        sample_id = f"{self.label}_{slot:06d}_{suffix}"
        extension = "jpg" if self.resolved.profile.output.image_format == "jpeg" else self.resolved.profile.output.image_format
        return sample_id, f"{sample_id}.{extension}"

    def commit_sample(
        self, record: dict[str, Any], image: np.ndarray, mask_archive: bytes, *, qa: bool
    ) -> dict[str, Any]:
        sample_id, filename = self.sample_identity(int(record["slot"]))
        image_path = self.root / "images" / filename
        temporary = image_path.with_name(image_path.stem + ".tmp" + image_path.suffix)
        started = perf_counter_ns()
        if self.resolved.profile.output.image_format in {"jpg", "jpeg"}:
            Image.fromarray(image).save(temporary, quality=self.resolved.profile.output.jpeg_quality, subsampling=1)
        else:
            Image.fromarray(image).save(temporary)
        os.replace(temporary, image_path)
        image_encode_write_ns = perf_counter_ns() - started
        record = dict(record)
        record["sample_id"] = sample_id
        record["image_path"] = f"images/{filename}"
        mask_path = self.root / "masks" / f"{sample_id}.npz"
        mask_temporary = mask_path.with_suffix(".npz.tmp")
        mask_started = perf_counter_ns()
        with mask_temporary.open("wb") as handle:
            handle.write(mask_archive)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(mask_temporary, mask_path)
        mask_write_ns = perf_counter_ns() - mask_started
        record["mask_evidence"] = {
            **dict(record["mask_evidence"]),
            "path": f"masks/{sample_id}.npz",
        }
        if qa:
            qa_started = perf_counter_ns()
            overlay = _draw_overlay(image, record.get("annotations", []))
            qa_path = self.root / "qa" / f"{sample_id}_overlay.jpg"
            Image.fromarray(overlay).save(qa_path, quality=90)
            policy = self.resolved.family.annotation
            decoded = (
                decode_mask_evidence(mask_archive, record["mask_evidence"])
                if record.get("annotations")
                else {}
            )
            segmentation = _draw_segmentation_qa(
                image,
                record.get("annotations", []),
                decoded,
                alpha_threshold=policy.alpha_threshold,
                semantics=policy.default_mask_semantics,
            )
            Image.fromarray(segmentation).save(self.root / "qa" / f"{sample_id}_segmentation.jpg", quality=90)
            qa_render_ns = perf_counter_ns() - qa_started
        timings = dict(record.get("stage_timings_ns", {}))
        timings["mask_write"] = mask_write_ns
        if qa:
            timings["qa_render"] = qa_render_ns
        timings["image_encode_write"] = image_encode_write_ns
        record["stage_timings_ns"] = timings
        _atomic_json(self.root / "state" / "samples" / f"{int(record['slot']):08d}.json", record)
        _append_jsonl(self.root / "samples.jsonl", record)
        return record

    def append_rejection(self, record: dict[str, Any]) -> None:
        slot = int(record["slot"])
        attempt = int(record["candidate_attempt"])
        _atomic_json(self.root / "state" / "rejections" / f"{slot:08d}_{attempt:08d}.json", record)
        _append_jsonl(self.root / "rejections.jsonl", record)

    def append_metric(self, record: dict[str, Any]) -> None:
        _append_jsonl(self.root / "metrics.jsonl", record)

    def write_summary(self, summary: dict[str, Any]) -> None:
        _atomic_json(self.root / "summary.json", summary)

    def write_qa_index(self) -> None:
        images = sorted((self.root / "qa").glob("*.jpg"))
        cards = "\n".join(
            f'<figure><img src="{image.name}" loading="lazy"><figcaption>{image.stem}</figcaption></figure>' for image in images
        )
        html = f"""<!doctype html><html><head><meta charset=\"utf-8\"><title>Dataset Generator QA</title>
<style>body{{font-family:system-ui;background:#111;color:#eee}}main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}img{{max-width:100%;height:auto}}figure{{margin:0;background:#222;padding:10px}}</style></head><body><h1>QA samples</h1><main>{cards}</main></body></html>"""
        (self.root / "qa" / "index.html").write_text(html, encoding="utf-8")
