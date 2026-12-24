from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, replace
from time import perf_counter_ns
from typing import Any

import cv2
import numpy as np

from .assets import AssetCatalog, AssetRecord
from .annotation_evidence import visible_coverages
from .backgrounds import BackgroundSample
from .background_adaptation import adapt_foreground_to_background
from .filters import TransformTrace, apply_pipeline_traced
from .imaging import composite_linear_srgb, read_rgba, resize_rgba, warp_rgba
from .scene_distractors import SceneDistractor, composite_distractors, sample_distractors
from .scene_occlusion import SceneOccluder, composite_occluders, sample_occluders
from .surface_effects import apply_scene_lighting, sample_lighting, sample_environmental_shade, sample_directional_shade
from .models import ResolvedProfile
from .placement_diagnostics import (
    bounded_spatial_histogram,
    build_rejection_record,
    clipped_sides,
    spatial_region,
)


BBox = tuple[int, int, int, int]


class SceneRejected(RuntimeError):
    """Reject a candidate while retaining bounded object-attempt evidence.

    Candidate-level failures can happen after the renderer has already learned why
    every foreground object was rejected.  Keeping that evidence on the exception
    prevents retry accounting from silently biasing placement studies toward only
    eventually accepted candidates.
    """

    def __init__(self, message: str, rejected_instances: list[dict[str, Any]] | tuple[dict[str, Any], ...] = ()) -> None:
        super().__init__(message)
        self.rejected_instances = tuple(rejected_instances)


def derive_seed(seed: int, slot: int, candidate_attempt: int, stream_name: str) -> int:
    payload = f"{seed}:{slot}:{candidate_attempt}:{stream_name}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big", signed=False)


def _object_size(asset: AssetRecord, long_side: float) -> tuple[float, float]:
    """Unrotated width and height of an object whose longest side is ``long_side``."""
    width, height = asset.content_size
    scale = long_side / max(width, height, 1)
    return width * scale, height * scale


@dataclass(frozen=True)
class PlannedInstance:
    asset: AssetRecord
    center: tuple[float, float]
    size_fraction: float
    angle_degrees: float
    object_attempt: int = 0

    def size(self, camera_width: float) -> tuple[float, float]:
        return _object_size(self.asset, camera_width * self.size_fraction)

    def signature(self) -> dict[str, Any]:
        return {
            "asset": self.asset.content_hash,
            "center": [round(value, 9) for value in self.center],
            "size_fraction": round(self.size_fraction, 9),
            "angle_degrees": round(self.angle_degrees, 9),
        }


@dataclass(frozen=True)
class ScenePlan:
    slot: int
    candidate_attempt: int
    canvas_size: tuple[int, int]
    camera_rect: tuple[float, float, float, float]
    scene_to_output: np.ndarray
    perspective_quad: np.ndarray
    recipe_id: str
    instances: tuple[PlannedInstance, ...]
    attempted_instances: int
    planning_rejections: tuple[dict[str, Any], ...]
    intentional_negative: bool
    appearance_seed: int
    occluders: tuple[SceneOccluder, ...] = ()
    distractors: tuple[SceneDistractor, ...] = ()

    def geometry_signature(self) -> str:
        payload = {
            "slot": self.slot,
            "attempt": self.candidate_attempt,
            "canvas_size": self.canvas_size,
            "camera_rect": [round(value, 9) for value in self.camera_rect],
            "scene_to_output": np.round(self.scene_to_output, 9).tolist(),
            "instances": [instance.signature() for instance in self.instances],
            "negative": self.intentional_negative,
        }
        if self.occluders:
            payload["occluders"] = [layer.geometry() for layer in self.occluders]
        if self.distractors:
            payload["distractors"] = [layer.geometry() for layer in self.distractors]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Annotation:
    instance_id: str
    class_id: int
    class_name: str
    bbox: BBox
    normalized_bbox: tuple[float, float, float, float]
    visible_bbox_fraction: float
    source_asset: str
    source_content_hash: str
    source_group: str
    asset_to_scene: np.ndarray
    asset_to_output: np.ndarray
    object_attempt: int
    sampled_scale: float
    sampled_rotation_degrees: float
    requested_objects: int
    region: str
    visible_support_fraction: float = 1.0


@dataclass(frozen=True)
class RenderedScene:
    image: np.ndarray
    annotations: tuple[Annotation, ...]
    full_coverages: tuple[np.ndarray, ...]
    visible_coverages: tuple[np.ndarray, ...]
    scene_to_output: np.ndarray
    coverage_fraction: float
    rejected_instances: tuple[dict[str, Any], ...]
    exclusive_timings_ns: dict[str, int]
    effect_traces: tuple[dict[str, Any], ...]
    scene_effects: dict[str, Any]

    @property
    def instance_masks(self) -> tuple[np.ndarray, ...]:
        """Compatibility alias for consumers that historically used final visible masks."""
        return self.visible_coverages


def _weighted_choice(
    records: tuple[AssetRecord, ...],
    rng: np.random.Generator,
    group_weights: dict[str, float],
    asset_weights: dict[str, float],
) -> AssetRecord:
    candidates = list(records)
    if group_weights:
        present = {record.group for record in records}
        unknown = set(group_weights) - present
        if unknown:
            raise ValueError(f"Unknown foreground groups in weights: {sorted(unknown)}")
        candidates = [record for record in records if group_weights.get(record.group, 0.0) > 0]
        weights = np.array(
            [group_weights.get(record.group, 0.0) * asset_weights.get(record.logical_path, 1.0) for record in candidates],
            dtype=np.float64,
        )
    else:
        weights = np.array([asset_weights.get(record.logical_path, 1.0) for record in candidates], dtype=np.float64)
    if not candidates or weights.sum() <= 0:
        raise ValueError("No foreground assets have positive sampling weight")
    weights /= weights.sum()
    return candidates[int(rng.choice(len(candidates), p=weights))]


def _shoelace_area(points: np.ndarray) -> float:
    x = points[:, 0]
    y = points[:, 1]
    return float(0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))


class ScenePlanner:
    def __init__(self, resolved: ResolvedProfile, catalog: AssetCatalog) -> None:
        self.resolved = resolved
        self.profile = resolved.profile
        self.catalog = catalog

    def plan(self, slot: int, candidate_attempt: int) -> ScenePlan:
        seed = self.profile.run.seed
        geometry_rng = np.random.default_rng(derive_seed(seed, slot, candidate_attempt, "geometry"))
        foreground_rng = np.random.default_rng(derive_seed(seed, slot, candidate_attempt, "foreground-assets"))
        background_rng = np.random.default_rng(derive_seed(seed, slot, candidate_attempt, "background-recipe"))
        # Fixed per slot: redrawing on retry would turn rejected positives into extra empty images.
        negative_rng = np.random.default_rng(derive_seed(seed, slot, 0, "negative"))
        appearance_seed = derive_seed(seed, slot, candidate_attempt, "appearance")

        out_w, out_h = self.profile.output.image_size
        scene_w = max(out_w + 2, int(np.ceil(out_w * self.profile.scene.canvas_scale)))
        scene_h = max(out_h + 2, int(np.ceil(out_h * self.profile.scene.canvas_scale)))
        crop_scale = float(geometry_rng.uniform(*self.profile.scene.camera.crop_scale))
        camera_w = min(scene_w * 0.9, out_w * crop_scale)
        camera_h = min(scene_h * 0.9, out_h * crop_scale)
        jitter_x = float(geometry_rng.uniform(*self.profile.scene.camera.center_jitter_x)) * camera_w
        jitter_y = float(geometry_rng.uniform(*self.profile.scene.camera.center_jitter_y)) * camera_h
        camera_x = np.clip((scene_w - camera_w) / 2.0 + jitter_x, 1.0, scene_w - camera_w - 1.0)
        camera_y = np.clip((scene_h - camera_h) / 2.0 + jitter_y, 1.0, scene_h - camera_h - 1.0)

        src = np.float32([[0, 0], [scene_w, 0], [scene_w, scene_h], [0, scene_h]])
        dst = src.copy()
        perspective = self.profile.scene.perspective
        if geometry_rng.random() <= perspective.probability:
            dst[:, 0] += geometry_rng.uniform(*perspective.corner_offset_x, size=4) * camera_w
            dst[:, 1] += geometry_rng.uniform(*perspective.corner_offset_y, size=4) * camera_h
        if not cv2.isContourConvex(dst.reshape(-1, 1, 2)):
            raise SceneRejected("sampled perspective quadrilateral is not convex")
        area_fraction = _shoelace_area(dst) / float(scene_w * scene_h)
        if area_fraction < perspective.min_area_fraction:
            raise SceneRejected(f"sampled perspective area fraction {area_fraction:.4f} is below minimum")
        scene_homography = cv2.getPerspectiveTransform(src, dst)
        crop_transform = np.array(
            [[out_w / camera_w, 0.0, -camera_x * out_w / camera_w], [0.0, out_h / camera_h, -camera_y * out_h / camera_h], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        scene_to_output = crop_transform @ scene_homography

        weights = self.profile.background_synthesis.recipe_weights
        recipe_names = list(weights)
        recipe_probabilities = np.array([weights[name] for name in recipe_names], dtype=np.float64)
        recipe_probabilities /= recipe_probabilities.sum()
        recipe_id = str(background_rng.choice(recipe_names, p=recipe_probabilities))

        intentional_negative = negative_rng.random() < self.profile.run.negative_fraction
        instances: list[PlannedInstance] = []
        planning_rejections: list[dict[str, Any]] = []
        occupied: list[tuple[float, float, float, float]] = []
        attempted_instances = 0
        if not intentional_negative:
            low, high = self.profile.sampling.instances_per_image
            count = int(geometry_rng.integers(low, high + 1))
            attempted_instances = count
            for object_attempt in range(count):
                foreground_source = self.profile.assets.foregrounds
                asset = _weighted_choice(
                    self.catalog.foregrounds,
                    foreground_rng,
                    foreground_source.group_weights,
                    foreground_source.asset_weights,
                )
                size_fraction = float(geometry_rng.uniform(*self.profile.sampling.foreground_size))
                rotation = self.resolved.family.rotation
                angle = float(geometry_rng.uniform(*rotation.angle_degrees)) if geometry_rng.random() <= rotation.probability else 0.0
                estimated_w, estimated_h = _object_size(asset, camera_w * size_fraction)
                radius_w = np.hypot(estimated_w, estimated_h) / 2.0
                radius_h = radius_w
                spacing_x = self.profile.sampling.bbox_spacing * camera_w
                spacing_y = self.profile.sampling.bbox_spacing * camera_h
                placed = False
                attempted_centers: list[tuple[float, float]] = []
                blocking_count = 0
                best_failed: dict[str, Any] | None = None
                for _placement_attempt in range(self.profile.sampling.placement_attempts):
                    margin_x = radius_w * 0.15
                    margin_y = radius_h * 0.15
                    center_x = float(geometry_rng.uniform(camera_x - margin_x, camera_x + camera_w + margin_x))
                    center_y = float(geometry_rng.uniform(camera_y - margin_y, camera_y + camera_h + margin_y))
                    bbox = (
                        center_x - radius_w - spacing_x,
                        center_y - radius_h - spacing_y,
                        center_x + radius_w + spacing_x,
                        center_y + radius_h + spacing_y,
                    )
                    attempted_centers.append(
                        ((center_x - camera_x) / max(camera_w, 1.0), (center_y - camera_y) / max(camera_h, 1.0))
                    )
                    blockers = sum(
                        not (bbox[2] <= other[0] or other[2] <= bbox[0] or bbox[3] <= other[1] or other[3] <= bbox[1])
                        for other in occupied
                    )
                    if blockers:
                        blocking_count += blockers
                        candidate = {"bbox": [round(value, 3) for value in bbox], "blocking_count": blockers}
                        if best_failed is None or blockers < best_failed["blocking_count"]:
                            best_failed = candidate
                        continue
                    occupied.append(bbox)
                    instances.append(PlannedInstance(asset, (center_x, center_y), size_fraction, angle, object_attempt))
                    placed = True
                    break
                if not placed:
                    best_projected = (
                        _transform_bbox(scene_to_output, tuple(best_failed["bbox"])) if best_failed else None
                    )
                    planning_rejections.append(
                        build_rejection_record(
                            slot=slot,
                            candidate_attempt=candidate_attempt,
                            object_attempt=object_attempt,
                            asset=asset.logical_path,
                            class_name=asset.class_name,
                            group=asset.group,
                            scale=size_fraction,
                            rotation_degrees=angle,
                            estimated_size=(estimated_w, estimated_h),
                            requested_objects=count,
                            stage="planner.placement",
                            reason="placement_attempts_exhausted",
                            placement_attempts=len(attempted_centers),
                            blocking_counts={"overlap": blocking_count},
                            spatial_histogram=bounded_spatial_histogram(attempted_centers),
                            best_failed=best_failed,
                            projected_bbox=best_projected,
                            clipped_sides=clipped_sides(best_projected, out_w, out_h) if best_projected else (),
                            region=(
                                spatial_region(
                                    (best_projected[0] + best_projected[2]) / 2,
                                    (best_projected[1] + best_projected[3]) / 2,
                                    out_w,
                                    out_h,
                                )
                                if best_projected
                                else "unplaced"
                            ),
                        )
                    )

        return ScenePlan(
            slot=slot,
            candidate_attempt=candidate_attempt,
            canvas_size=(scene_w, scene_h),
            camera_rect=(float(camera_x), float(camera_y), float(camera_w), float(camera_h)),
            scene_to_output=scene_to_output,
            perspective_quad=dst.astype(np.float64),
            recipe_id=recipe_id,
            instances=tuple(instances),
            attempted_instances=attempted_instances,
            planning_rejections=tuple(planning_rejections),
            intentional_negative=intentional_negative,
            appearance_seed=appearance_seed,
            occluders=sample_occluders(self.profile.scene.occlusion,
                                      (float(camera_x),float(camera_y),float(camera_w),float(camera_h)),
                                      np.random.default_rng(derive_seed(seed,slot,candidate_attempt,"scene-occlusion"))),
            distractors=sample_distractors(
                self.profile.scene.distractors, (float(camera_x), float(camera_y), float(camera_w), float(camera_h)),
                [(*item.center, float(np.hypot(*item.size(camera_w)))/2)
                 for item in instances],
                np.random.default_rng(derive_seed(seed, slot, candidate_attempt, "scene-distractors"))),
        )


def _scene_support(alpha: np.ndarray, raster_to_scene: np.ndarray, threshold: int) -> tuple[int, int, np.ndarray]:
    """Rasterize a placed foreground into a bounded, un-clipped scene crop."""
    height, width = alpha.shape
    x1, y1, x2, y2 = _transform_bbox(raster_to_scene, (-0.5, -0.5, width - 0.5, height - 0.5))
    left, top = math.floor(x1), math.floor(y1)
    size = (math.ceil(x2) - left + 1, math.ceil(y2) - top + 1)
    matrix = raster_to_scene[:2].copy()
    matrix[:, 2] -= (left, top)
    coverage = cv2.warpAffine(alpha, matrix, size, flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return left, top, coverage > threshold


def _pixel_centre(matrix: np.ndarray) -> np.ndarray:
    """Convert a transform between continuous coordinates to pixel-centre coordinates.

    OpenCV puts the centre of the first pixel at (0, 0); continuous coordinates put its corner there.
    """
    shift = np.array([[1.0, 0.0, 0.5], [0.0, 1.0, 0.5], [0.0, 0.0, 1.0]])
    return np.linalg.inv(shift) @ matrix @ shift


def _placement_transforms(
    instance: PlannedInstance, camera_width: float
) -> tuple[tuple[int, int], np.ndarray, np.ndarray]:
    """Return the working raster size and artwork-to-scene and artwork-to-raster transforms.

    The artwork is only reduced, never enlarged, before the final warp. Rotation belongs to the
    transform, so it cannot change object size.
    """
    x1, y1, x2, y2 = instance.asset.content_box or (0, 0, instance.asset.width, instance.asset.height)
    width, height = x2 - x1, y2 - y1
    scale = camera_width * instance.size_fraction / max(width, height)
    reduction = min(1.0, scale)
    raster = max(1, round(width * reduction)), max(1, round(height * reduction))
    to_raster = np.diag((raster[0] / width, raster[1] / height, 1.0)) @ np.array(
        [[1.0, 0.0, -x1], [0.0, 1.0, -y1], [0.0, 0.0, 1.0]]
    )
    to_scene = np.eye(3)
    to_scene[:2] = cv2.getRotationMatrix2D(((x1 + x2) / 2, (y1 + y2) / 2), instance.angle_degrees, scale)
    to_scene[:2, 2] += (instance.center[0] - (x1 + x2) / 2, instance.center[1] - (y1 + y2) / 2)
    return raster, _pixel_centre(to_scene), _pixel_centre(to_raster)


def _support_outline(support: np.ndarray) -> np.ndarray:
    """Convex outline of supported pixels in pixel-centre coordinates, including pixel corners."""
    contours, _ = cv2.findContours(support.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    points = np.concatenate(contours)[:, 0, :].astype(np.float32)
    corners = np.array([[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]], dtype=np.float32)
    return cv2.convexHull((points[:, None] + corners).reshape(-1, 1, 2))


def _projected_bbox(matrix: np.ndarray, outline: np.ndarray) -> tuple[float, float, float, float]:
    """Unclipped output box in continuous pixels, where the first pixel spans 0 to 1."""
    points = cv2.perspectiveTransform(outline.astype(np.float64), matrix)[:, 0, :] + 0.5
    return float(points[:, 0].min()), float(points[:, 1].min()), float(points[:, 0].max()), float(points[:, 1].max())


def _supports_intersect(a: tuple[int, int, np.ndarray], b: tuple[int, int, np.ndarray]) -> bool:
    ax, ay, am = a
    bx, by, bm = b
    left, top = max(ax, bx), max(ay, by)
    right = min(ax + am.shape[1], bx + bm.shape[1])
    bottom = min(ay + am.shape[0], by + bm.shape[0])
    return (left < right and top < bottom and bool(np.any(
        am[top-ay:bottom-ay, left-ax:right-ax] & bm[top-by:bottom-by, left-bx:right-bx])))


def _bbox_from_mask(mask: np.ndarray, threshold: int = 8) -> BBox | None:
    ys, xs = np.where(mask > threshold)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)


def _transform_bbox(matrix: np.ndarray, bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = bbox
    points = np.array([[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]], dtype=np.float32)
    transformed = cv2.perspectiveTransform(points, matrix.astype(np.float64))[0]
    return (
        float(transformed[:, 0].min()),
        float(transformed[:, 1].min()),
        float(transformed[:, 0].max()),
        float(transformed[:, 1].max()),
    )


class SceneRenderer:
    def __init__(self, resolved: ResolvedProfile, clock=perf_counter_ns) -> None:
        self.resolved = resolved
        self.profile = resolved.profile
        self.clock = clock

    @staticmethod
    def _trace_record(trace: TransformTrace, instance_index: int | None = None) -> dict[str, Any]:
        record = {
            "id": trace.id,
            "type": trace.type,
            "stage": trace.stage,
            "applied": trace.applied,
            "seed": trace.seed,
            "duration_ns": trace.duration_ns,
            "input_pixels": trace.input_pixels,
            "applied_params": list(trace.applied_params),
        }
        if instance_index is not None:
            record["instance_index"] = instance_index
        return record

    def render(self, plan: ScenePlan, background: BackgroundSample) -> RenderedScene:
        out_w, out_h = self.profile.output.image_size
        if background.image.shape[:2] != (plan.canvas_size[1], plan.canvas_size[0]):
            raise ValueError("Background sample size does not match scene canvas")
        timings: dict[str, int] = {}
        effect_traces: list[dict[str, Any]] = []
        background_image, traces = apply_pipeline_traced(
            background.image,
            self.profile.appearance.background,
            plan.appearance_seed,
            "background",
            clock=self.clock,
        )
        timings["background_effects"] = sum(trace.duration_ns for trace in traces)
        effect_traces.extend(self._trace_record(trace) for trace in traces)
        affine = self.profile.scene.background_affine
        affine_rng = np.random.default_rng(derive_seed(plan.appearance_seed, 0, 0, "background-affine"))
        angle = float(affine_rng.uniform(*affine.rotation_degrees))
        scale = float(affine_rng.uniform(*affine.scale))
        tx = float(affine_rng.uniform(*affine.translation_x)) * plan.canvas_size[0]
        ty = float(affine_rng.uniform(*affine.translation_y)) * plan.canvas_size[1]
        started = self.clock()
        affine_matrix = cv2.getRotationMatrix2D((plan.canvas_size[0] / 2, plan.canvas_size[1] / 2), angle, scale)
        affine_matrix[:, 2] += (tx, ty)
        background_image = cv2.warpAffine(
            background_image,
            affine_matrix,
            plan.canvas_size,
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT_101,
        )
        timings["background_affine"] = max(0, self.clock() - started)
        started = self.clock()
        rendered = cv2.warpPerspective(
            background_image,
            plan.scene_to_output,
            (out_w, out_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        timings["background_perspective"] = max(0, self.clock() - started)
        started = self.clock()
        coverage_source = np.full((plan.canvas_size[1], plan.canvas_size[0]), 255, dtype=np.uint8)
        coverage = cv2.warpPerspective(
            coverage_source,
            plan.scene_to_output,
            (out_w, out_h),
            flags=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )
        coverage_fraction = float(np.mean(coverage == 255))
        if coverage_fraction < 1.0:
            raise SceneRejected(f"background coverage incomplete: {coverage_fraction:.6f}")
        timings["background_coverage"] = max(0, self.clock() - started)

        if plan.distractors:
            started = self.clock()
            try:
                rendered = composite_distractors(rendered, plan.distractors, plan.scene_to_output,
                                                 compositing=self.profile.scene.compositing)
            except ValueError as exc:
                raise SceneRejected(f"distractor projection rejected: {exc}") from exc
            timings["scene_distractors"] = max(0, self.clock() - started)

        context_config = self.profile.scene.foreground_context
        context_enabled = (context_config is not None and context_config.probability > 0
                           and context_config.strength[1] > 0)
        context_background = rendered.copy() if context_enabled else None
        context_records: list[dict[str, Any]] = []
        annotations: list[Annotation] = []
        masks: list[np.ndarray] = []
        scene_supports: list[tuple[int, int, np.ndarray]] = []
        rejected: list[dict[str, Any]] = []
        camera_w = plan.camera_rect[2]
        for index, instance in enumerate(plan.instances):
            common_rejection = {
                "slot": plan.slot,
                "candidate_attempt": plan.candidate_attempt,
                "object_attempt": instance.object_attempt,
                "asset": instance.asset.logical_path,
                "class_name": instance.asset.class_name,
                "group": instance.asset.group,
                "scale": instance.size_fraction,
                "rotation_degrees": instance.angle_degrees,
                "estimated_size": instance.size(camera_w),
                "requested_objects": plan.attempted_instances,
            }
            started = self.clock()
            rgba = read_rgba(instance.asset.path)
            timings["foreground_decode"] = timings.get("foreground_decode", 0) + max(0, self.clock() - started)
            foreground_seed = derive_seed(plan.appearance_seed, index, 0, "foreground-appearance")
            rgba, traces = apply_pipeline_traced(
                rgba,
                self.profile.appearance.foreground,
                foreground_seed,
                f"foreground:{index}",
                preserve_alpha=True,
                clock=self.clock,
            )
            timings["foreground_effects"] = timings.get("foreground_effects", 0) + sum(trace.duration_ns for trace in traces)
            effect_traces.extend(self._trace_record(trace, index) for trace in traces)
            started = self.clock()
            premultiplied = self.profile.scene.foreground_resampling == "premultiplied"
            if instance.asset.content_box is not None:
                x1, y1, x2, y2 = instance.asset.content_box
                rgba = rgba[y1:y2, x1:x2]
            raster_size, asset_to_scene, asset_to_raster = _placement_transforms(instance, camera_w)
            if raster_size != (rgba.shape[1], rgba.shape[0]):
                rgba = resize_rgba(rgba, raster_size, premultiplied=premultiplied)
            timings["foreground_resize"] = timings.get("foreground_resize", 0) + max(0, self.clock() - started)
            started = self.clock()
            threshold = self.resolved.family.annotation.alpha_threshold
            local_support = rgba[:, :, 3] > threshold
            if not local_support.any():
                timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
                rejected.append(build_rejection_record(**common_rejection, stage="renderer.alpha", reason="empty_alpha"))
                continue
            asset_to_output = plan.scene_to_output @ asset_to_scene
            raster_to_scene = asset_to_scene @ np.linalg.inv(asset_to_raster)
            raster_to_output = plan.scene_to_output @ raster_to_scene
            full_bbox = _projected_bbox(raster_to_output, _support_outline(local_support))
            timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
            started = self.clock()
            if premultiplied:
                warped = warp_rgba(rgba, raster_to_output, (out_w, out_h), premultiplied=True)
                warped_rgb, warped_alpha = warped[:, :, :3], warped[:, :, 3].copy()
                # Retained coverage must not pin the full four-channel warp.
            else:
                warped_rgb = cv2.warpPerspective(
                    rgba[:, :, :3],
                    raster_to_output,
                    (out_w, out_h),
                    flags=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_CONSTANT,
                    borderValue=(0, 0, 0),
                )
                warped_alpha = cv2.warpPerspective(
                    rgba[:, :, 3],
                    raster_to_output,
                    (out_w, out_h),
                    flags=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_CONSTANT,
                    borderValue=0,
                )
            timings["foreground_warp"] = timings.get("foreground_warp", 0) + max(0, self.clock() - started)
            started = self.clock()
            clipped_bbox = _bbox_from_mask(warped_alpha, threshold)
            if clipped_bbox is None:
                timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
                rejected.append(
                    build_rejection_record(
                        **common_rejection,
                        stage="renderer.visibility",
                        reason="outside_frame",
                        projected_bbox=full_bbox,
                        clipped_sides=clipped_sides(full_bbox, out_w, out_h),
                        visibility=0.0,
                        region=spatial_region((full_bbox[0] + full_bbox[2]) / 2, (full_bbox[1] + full_bbox[3]) / 2, out_w, out_h),
                    )
                )
                continue
            full_area = max(1e-9, (full_bbox[2] - full_bbox[0]) * (full_bbox[3] - full_bbox[1]))
            clipped_area = float((clipped_bbox[2] - clipped_bbox[0]) * (clipped_bbox[3] - clipped_bbox[1]))
            visible_fraction = min(1.0, clipped_area / full_area)
            if visible_fraction < self.profile.sampling.min_visible_bbox_fraction:
                timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
                rejected.append(
                    build_rejection_record(
                        **common_rejection,
                        stage="renderer.visibility",
                        reason="visible_bbox_fraction",
                        projected_bbox=full_bbox,
                        clipped_bbox=clipped_bbox,
                        clipped_sides=clipped_sides(full_bbox, out_w, out_h),
                        visibility=visible_fraction,
                        region=spatial_region((clipped_bbox[0] + clipped_bbox[2]) / 2, (clipped_bbox[1] + clipped_bbox[3]) / 2, out_w, out_h),
                    )
                )
                continue
            support = warped_alpha > threshold
            scene_support = _scene_support(rgba[:, :, 3], raster_to_scene, threshold)
            if (any(_supports_intersect(scene_support, previous) for previous in scene_supports)
                    or any(np.any(support & (previous > threshold)) for previous in masks)):
                rejected.append(build_rejection_record(
                    **common_rejection, stage="renderer.placement", reason="foreground_support_overlap",
                    projected_bbox=full_bbox, clipped_bbox=clipped_bbox, visibility=visible_fraction,
                    region=spatial_region((clipped_bbox[0] + clipped_bbox[2]) / 2,
                                          (clipped_bbox[1] + clipped_bbox[3]) / 2, out_w, out_h),
                ))
                timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
                continue
            timings["foreground_visibility"] = timings.get("foreground_visibility", 0) + max(0, self.clock() - started)
            if context_enabled:
                context_started = self.clock()
                context_seed = derive_seed(self.profile.run.seed, plan.slot, plan.candidate_attempt,
                                           f"foreground-context:{instance.object_attempt}")
                context_rng = np.random.default_rng(context_seed)
                applied = bool(context_rng.random() < context_config.probability)
                detail: dict[str, Any] = {"object_attempt": instance.object_attempt, "seed": context_seed,
                                         "applied": applied}
                if applied:
                    strength = float(context_rng.uniform(*context_config.strength))
                    packed = np.dstack((warped_rgb, warped_alpha))
                    adapted, evidence = adapt_foreground_to_background(
                        packed, context_background, strength=strength,
                        radius_fraction=context_config.radius_fraction,
                        max_brightness_shift=context_config.max_brightness_shift,
                        max_color_shift=context_config.max_color_shift)
                    warped_rgb = adapted[:, :, :3]
                    detail.update(evidence)
                    detail["applied"] = evidence["background_fallback"] is None
                context_records.append(detail)
                timings["foreground_context"] = timings.get("foreground_context", 0) + max(0, self.clock() - context_started)
            started = self.clock()
            alpha = warped_alpha[:, :, None].astype(np.float32) / 255.0
            if self.profile.scene.compositing == "linear-srgb":
                rendered = composite_linear_srgb(rendered, warped_rgb, alpha[:, :, 0])
            else:
                rendered = np.clip(warped_rgb.astype(np.float32) * alpha + rendered.astype(np.float32) * (1.0 - alpha), 0, 255).astype(np.uint8)
            timings["foreground_composition"] = timings.get("foreground_composition", 0) + max(0, self.clock() - started)
            started = self.clock()
            x1, y1, x2, y2 = clipped_bbox
            normalized_bbox = (
                ((x1 + x2) / 2.0) / out_w,
                ((y1 + y2) / 2.0) / out_h,
                (x2 - x1) / out_w,
                (y2 - y1) / out_h,
            )
            annotations.append(
                Annotation(
                    instance_id=f"instance-{index:03d}",
                    class_id=int(instance.asset.class_id),
                    class_name=str(instance.asset.class_name),
                    bbox=clipped_bbox,
                    normalized_bbox=normalized_bbox,
                    visible_bbox_fraction=visible_fraction,
                    source_asset=instance.asset.logical_path,
                    source_content_hash=instance.asset.content_hash,
                    source_group=instance.asset.group,
                    asset_to_scene=asset_to_scene,
                    asset_to_output=asset_to_output,
                    object_attempt=instance.object_attempt,
                    sampled_scale=instance.size_fraction,
                    sampled_rotation_degrees=instance.angle_degrees,
                    requested_objects=plan.attempted_instances,
                    region=spatial_region((x1 + x2) / 2, (y1 + y2) / 2, out_w, out_h),
                )
            )
            masks.append(warped_alpha)
            scene_supports.append(scene_support)
            timings["foreground_annotation"] = timings.get("foreground_annotation", 0) + max(0, self.clock() - started)

        started = self.clock()
        try:
            rendered, external_coverage = composite_occluders(rendered, plan.occluders, plan.scene_to_output,
                                                        compositing=self.profile.scene.compositing)
        except ValueError as exc:
            raise SceneRejected(f"occluder projection rejected: {exc}",rejected) from exc
        timings["scene_occlusion"] = max(0,self.clock()-started)
        started = self.clock()
        final_visible = visible_coverages(masks,external_coverage if plan.occluders else None)
        visible_annotations: list[Annotation] = []
        kept_full: list[np.ndarray] = []
        kept_visible: list[np.ndarray] = []
        threshold = self.resolved.family.annotation.alpha_threshold
        floor = self.profile.scene.occlusion.min_visible_support if self.profile.scene.occlusion is not None else 0.
        for annotation, full, coverage in zip(annotations, masks, final_visible):
            final_bbox = _bbox_from_mask(coverage, threshold)
            fraction = float(np.count_nonzero(coverage > threshold)/max(1,np.count_nonzero(full > threshold)))
            if final_bbox is None or fraction < floor:
                x1,y1,x2,y2 = annotation.bbox
                rejected.append(build_rejection_record(
                    slot=plan.slot,candidate_attempt=plan.candidate_attempt,object_attempt=annotation.object_attempt,
                    asset=annotation.source_asset,class_name=annotation.class_name,group=annotation.source_group,
                    scale=annotation.sampled_scale,rotation_degrees=annotation.sampled_rotation_degrees,
                    estimated_size=(x2-x1,y2-y1),requested_objects=plan.attempted_instances,
                    stage="renderer.occlusion",reason="fully_occluded" if final_bbox is None else "visible_support_below_floor",
                    projected_bbox=annotation.bbox, visibility=fraction))
                if (final_bbox is not None and self.profile.scene.occlusion is not None
                        and self.profile.scene.occlusion.visibility_policy == "reject-visible-below-floor"):
                    raise SceneRejected("visible foreground falls below occlusion visibility floor", rejected)
                continue
            x1,y1,x2,y2 = final_bbox
            visible_annotations.append(replace(annotation,bbox=final_bbox,visible_support_fraction=fraction,
                normalized_bbox=(((x1+x2)/2)/out_w,((y1+y2)/2)/out_h,(x2-x1)/out_w,(y2-y1)/out_h)))
            kept_full.append(full)
            kept_visible.append(coverage)
        timings["post_occlusion_annotation"] = max(0,self.clock()-started)
        if not visible_annotations and not plan.intentional_negative:
            raise SceneRejected("candidate has no accepted foreground annotations after occlusion",rejected)
        if self.profile.sampling.count_policy == "require-count" and len(visible_annotations) != plan.attempted_instances:
            for annotation in visible_annotations:
                x1,y1,x2,y2 = annotation.bbox
                rejected.append(build_rejection_record(
                    slot=plan.slot,candidate_attempt=plan.candidate_attempt,object_attempt=annotation.object_attempt,
                    asset=annotation.source_asset,class_name=annotation.class_name,group=annotation.source_group,
                    scale=annotation.sampled_scale,rotation_degrees=annotation.sampled_rotation_degrees,
                    estimated_size=(x2-x1,y2-y1),requested_objects=plan.attempted_instances,
                    stage="candidate.count_policy",reason="valid_object_discarded_with_incomplete_candidate",
                    projected_bbox=annotation.bbox))
            raise SceneRejected("require-count: accepted object count differs from requested count after occlusion",rejected)
        lighting_seed = derive_seed(self.profile.run.seed, plan.slot, plan.candidate_attempt, "scene-lighting")
        started = self.clock()
        lighting = sample_lighting(self.profile.scene.lighting, np.random.default_rng(lighting_seed))
        shade_config = self.profile.scene.lighting.shade if self.profile.scene.lighting is not None else None
        shade_seed = derive_seed(self.profile.run.seed, plan.slot, plan.candidate_attempt, "scene-environmental-shade")
        shade = sample_environmental_shade(shade_config, np.random.default_rng(shade_seed))
        directional_config = self.profile.scene.lighting.directional_shade if self.profile.scene.lighting is not None else None
        directional_seed = derive_seed(self.profile.run.seed, plan.slot, plan.candidate_attempt, "scene-directional-shade")
        directional = sample_directional_shade(directional_config, np.random.default_rng(directional_seed))
        rendered = apply_scene_lighting(rendered, plan.scene_to_output, plan.canvas_size, lighting, shade, directional)
        if shade is not None:
            lighting = {**lighting, 'shade': {'seed': shade_seed, **shade}}
        if directional is not None:
            lighting = {**lighting, 'directional_shade': {'seed': directional_seed, **directional}}
        timings["scene_lighting"] = max(0, self.clock()-started)
        scene_effects = {
            "lighting": {"seed": lighting_seed, **lighting} if lighting is not None else None,
            "occlusion": {"seed": derive_seed(self.profile.run.seed,plan.slot,plan.candidate_attempt,"scene-occlusion"),
                          "configured": self.profile.scene.occlusion is not None,
                          "applied": bool(plan.occluders), "layers": [layer.evidence() for layer in plan.occluders],
                          "output_support_fraction": float(np.mean(external_coverage > threshold)) if external_coverage is not None else 0.,
                          "min_visible_support": floor,
                          "visibility_policy": (self.profile.scene.occlusion.visibility_policy
                                                if self.profile.scene.occlusion is not None else "legacy")},
        }
        if self.profile.scene.distractors is not None:
            scene_effects["distractors"] = {
                "seed": derive_seed(self.profile.run.seed, plan.slot, plan.candidate_attempt, "scene-distractors"),
                "applied": bool(plan.distractors), "objects": [layer.evidence() for layer in plan.distractors]}
        if context_enabled:
            scene_effects["foreground_context"] = {"objects": context_records, "reference": "unaltered projected background"}
        rendered, traces = apply_pipeline_traced(
            rendered,
            self.profile.appearance.final,
            derive_seed(plan.appearance_seed, 0, 0, "final-appearance"),
            "final",
            clock=self.clock,
        )
        timings["final_effects"] = sum(trace.duration_ns for trace in traces)
        effect_traces.extend(self._trace_record(trace) for trace in traces)
        return RenderedScene(
            image=rendered,
            annotations=tuple(visible_annotations),
            full_coverages=tuple(kept_full),
            visible_coverages=tuple(kept_visible),
            scene_to_output=plan.scene_to_output,
            coverage_fraction=coverage_fraction,
            rejected_instances=tuple(rejected),
            exclusive_timings_ns=timings,
            effect_traces=tuple(effect_traces),
            scene_effects=scene_effects,
        )
