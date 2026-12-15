from __future__ import annotations

import json
import math
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .annotation_evidence import decode_mask_evidence


class _LocalLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: list[str] = []

    def handle_starttag(self, _tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if key in {"href", "src"} and value and not value.startswith(("#", "http:", "https:", "data:")):
                self.values.append(value)


def _finding(code: str, message: str, artifact: str | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, **({"artifact": artifact} if artifact else {})}


def _json(path: Path, findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not value:
            raise ValueError("Expected a non-empty JSON object")
        return value
    except Exception as exc:
        findings.append(_finding("INVALID_JSON", f"{type(exc).__name__}: {exc}", path.name))
        return None


def _jsonl(path: Path, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                findings.append(_finding("INVALID_JSONL_RECORD", f"line {number}: expected an object", path.name))
                continue
            records.append(record)
        except json.JSONDecodeError as exc:
            findings.append(_finding("INVALID_JSONL", f"line {number}: {exc}", path.name))
    return records


def _pool_artifact(root: Path, value: object, findings: list[dict[str, Any]], *, code: str) -> Path | None:
    """Resolve a pool-relative artifact without allowing pool-root escape."""
    raw = str(value or "")
    candidate = Path(raw)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        findings.append(_finding(code, f"Artifact path escapes the pool root: {raw}", raw))
        return None
    return resolved


def inspect_pool(output_dir: str | Path) -> dict[str, Any]:
    """Treat corrupt pools as findings, including malformed nested record shapes."""
    try:
        return _inspect_pool(output_dir)
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError, OSError) as exc:
        return {
            "schema_version": 1, "status": "invalid", "pool": str(Path(output_dir).resolve()),
            "samples": 0, "findings": [_finding("INVALID_POOL_RECORD", f"{type(exc).__name__}: {exc}")],
        }


def _inspect_pool(output_dir: str | Path) -> dict[str, Any]:
    root = Path(output_dir).resolve()
    findings: list[dict[str, Any]] = []
    required = ["run.json", "summary.json", "samples.jsonl", "rejections.jsonl", "metrics.jsonl", "control.json", "control-events.jsonl", "qa/index.html"]
    for name in required:
        if not (root / name).is_file():
            findings.append(_finding("MISSING_ARTIFACT", f"Required artifact is missing: {name}", name))
    if findings:
        return {"schema_version": 1, "status": "invalid", "pool": str(root), "samples": 0, "findings": findings}

    manifest = _json(root / "run.json", findings)
    summary = _json(root / "summary.json", findings)
    control = _json(root / "control.json", findings)
    samples = _jsonl(root / "samples.jsonl", findings)
    _jsonl(root / "rejections.jsonl", findings)
    _jsonl(root / "metrics.jsonl", findings)
    _jsonl(root / "control-events.jsonl", findings)
    pool_schema = int(manifest.get("schema_version", 1)) if manifest else None
    mask_archives = 0
    if manifest and summary:
        family_block = manifest.get("family")
        declared_classes = (
            family_block.get("classes")
            if isinstance(family_block, dict)
            and isinstance(family_block.get("classes"), list)
            and family_block.get("classes")
            and all(isinstance(item, str) and item for item in family_block["classes"])
            else None
        )
        target = int(manifest.get("profile", {}).get("run", {}).get("num_images", -1))
        if int(summary.get("accepted_samples", -1)) != len(samples) or (summary.get("status") == "complete" and target != len(samples)):
            findings.append(_finding("SAMPLE_COUNT_DRIFT", "Manifest, summary, and samples.jsonl counts disagree"))
        if summary.get("contract_hash") != manifest.get("contract_hash"):
            findings.append(_finding("CONTRACT_HASH_DRIFT", "Summary and manifest contract hashes disagree"))
        expected_size = tuple(manifest.get("profile", {}).get("output", {}).get("image_size", ()))
        if len(expected_size) == 2:
            width, height = expected_size
            for sample in samples:
                image_path = _pool_artifact(root, sample.get("image_path"), findings, code="ARTIFACT_OUTSIDE_POOL")
                if image_path is None:
                    continue
                try:
                    with Image.open(image_path) as image:
                        image.load()
                        if image.size != expected_size:
                            findings.append(
                                _finding(
                                    "IMAGE_DIMENSION_MISMATCH",
                                    f"Expected {expected_size}, got {image.size}",
                                    str(image_path.relative_to(root)),
                                )
                            )
                except Exception as exc:
                    findings.append(_finding("IMAGE_DECODE_FAILED", f"{type(exc).__name__}: {exc}", str(image_path.relative_to(root))))
                    continue
                for annotation in sample.get("annotations", []):
                    if declared_classes is not None:
                        class_name = annotation.get("class_name")
                        if not isinstance(class_name, str) or class_name not in declared_classes:
                            findings.append(
                                _finding(
                                    "ANNOTATION_CLASS_INVALID",
                                    f"Undeclared class {class_name!r}",
                                    sample.get("sample_id"),
                                )
                            )
                        elif "class_id" in annotation:
                            class_id = annotation["class_id"]
                            if (
                                not isinstance(class_id, int)
                                or isinstance(class_id, bool)
                                or class_id != declared_classes.index(class_name)
                            ):
                                findings.append(
                                    _finding(
                                        "ANNOTATION_CLASS_ID_MISMATCH",
                                        f"Class ID {class_id!r} does not match class {class_name!r}",
                                        sample.get("sample_id"),
                                    )
                                )
                    x1, y1, x2, y2 = annotation.get("bbox", (-1, -1, -1, -1))
                    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in (x1, y1, x2, y2)):
                        raise ValueError("Annotation bbox requires four finite coordinates")
                    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
                        findings.append(_finding("ANNOTATION_OUT_OF_BOUNDS", f"Invalid bbox {annotation.get('bbox')}", sample.get("sample_id")))
                    nx, ny, nw, nh = annotation.get("normalized_bbox", (-1, -1, -1, -1))
                    if not (0 <= nx <= 1 and 0 <= ny <= 1 and 0 < nw <= 1 and 0 < nh <= 1):
                        findings.append(_finding("NORMALIZED_ANNOTATION_INVALID", f"Invalid normalized bbox {annotation.get('normalized_bbox')}", sample.get("sample_id")))
                if pool_schema == 2:
                    evidence = sample.get("mask_evidence")
                    if not isinstance(evidence, dict) or not evidence.get("path"):
                        findings.append(_finding("MASK_EVIDENCE_MISSING", "Pool-v2 sample lacks mask evidence", sample.get("sample_id")))
                        continue
                    mask_path = _pool_artifact(root, evidence["path"], findings, code="ARTIFACT_OUTSIDE_POOL")
                    if mask_path is None:
                        continue
                    try:
                        decoded = decode_mask_evidence(mask_path.read_bytes(), evidence)
                        mask_archives += 1
                    except Exception as exc:
                        findings.append(_finding("MASK_EVIDENCE_INVALID", f"{type(exc).__name__}: {exc}", str(evidence.get("path"))))
                        continue
                    annotation_ids = {str(item.get("instance_id", "")) for item in sample.get("annotations", [])}
                    if annotation_ids != set(decoded):
                        findings.append(_finding("MASK_INSTANCE_DRIFT", "Mask and annotation instance IDs disagree", sample.get("sample_id")))
                    threshold = int(evidence.get("alpha_threshold", manifest.get("annotation_policy", {}).get("alpha_threshold", 8)))
                    for annotation in sample.get("annotations", []):
                        instance_id = str(annotation.get("instance_id", ""))
                        if instance_id not in decoded:
                            continue
                        full = decoded[instance_id]["full"]
                        visible = decoded[instance_id]["visible"]
                        if np.any(visible > full):
                            findings.append(_finding("MASK_SEMANTICS_INVALID", "Visible coverage exceeds full coverage", instance_id))
                        ys, xs = np.where(visible > threshold)
                        if not len(xs):
                            findings.append(_finding("MASK_EMPTY", "Accepted instance has empty visible coverage", instance_id))
                            continue
                        derived = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
                        if derived != list(annotation.get("bbox", ())):
                            findings.append(_finding("MASK_BBOX_MISMATCH", f"Mask-derived bbox {derived} differs from annotation {annotation.get('bbox')}", instance_id))
    if control and summary and control.get("actual_state") != summary.get("status"):
        findings.append(_finding("TERMINAL_STATE_DRIFT", "Control and summary terminal states disagree"))

    qa_index = root / "qa" / "index.html"
    parser = _LocalLinks()
    parser.feed(qa_index.read_text(encoding="utf-8"))
    for value in parser.values:
        target = _pool_artifact(root, qa_index.parent.relative_to(root) / value, findings, code="QA_LINK_OUTSIDE_POOL")
        if target is not None and not target.is_file():
            findings.append(_finding("BROKEN_QA_LINK", f"QA link does not resolve: {value}", f"qa/{value}"))
    return {
        "schema_version": 1,
        "status": "valid" if not findings else "invalid",
        "pool": str(root),
        "pool_schema_version": pool_schema,
        "samples": len(samples),
        "mask_archives": mask_archives,
        "qa_links": len(parser.values),
        "findings": findings,
    }
