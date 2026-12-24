from __future__ import annotations

from pathlib import Path
import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator, model_serializer


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunConfig(StrictModel):
    label: str = Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    tags: tuple[str, ...] = ()
    num_images: int = Field(default=10, ge=1)
    seed: int = 42
    negative_fraction: float = Field(default=0.0, ge=0.0, le=1.0)
    max_candidate_attempts: int = Field(default=10, ge=1)
    max_wall_seconds: float | None = Field(default=None, gt=0)
    max_rejection_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class AssetSourceConfig(StrictModel):
    paths: tuple[str, ...]
    recursive: bool = True
    catalog_file: str | None = None
    group_weights: dict[str, float] = Field(default_factory=dict)
    asset_weights: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_weights(self) -> "AssetSourceConfig":
        for name, weights in (("group_weights", self.group_weights), ("asset_weights", self.asset_weights)):
            if any(value < 0 for value in weights.values()):
                raise ValueError(f"{name} values must be non-negative")
            if weights and not any(value > 0 for value in weights.values()):
                raise ValueError(f"{name} must contain a positive value")
        return self


class PartitionSelection(StrictModel):
    manifest_file: str
    split: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")


class AssetsConfig(StrictModel):
    backgrounds: AssetSourceConfig
    foregrounds: AssetSourceConfig
    partition: PartitionSelection | None = None


class OutputConfig(StrictModel):
    image_size: tuple[int, int] = (1280, 1280)
    image_format: Literal["jpg", "jpeg", "png"] = "jpg"
    jpeg_quality: int = Field(default=95, ge=1, le=100)

    @model_validator(mode="after")
    def validate_image_size(self) -> "OutputConfig":
        if len(self.image_size) != 2 or min(self.image_size) < 1:
            raise ValueError("image_size must be [width, height] with positive values")
        return self


def _ordered_range(value: tuple[float, float], name: str, minimum: float | None = None) -> None:
    if len(value) != 2 or value[0] > value[1]:
        raise ValueError(f"{name} must be an ordered two-item range")
    if minimum is not None and value[0] < minimum:
        raise ValueError(f"{name} values must be >= {minimum}")


class SamplingConfig(StrictModel):
    count_policy: Literal["best-effort", "require-count"] = "best-effort"
    instances_per_image: tuple[int, int] = (1, 2)
    foreground_size: tuple[float, float] = (0.20, 0.45)
    bbox_spacing: float = Field(default=0.015, ge=0.0)
    placement_attempts: int = Field(default=50, ge=1)
    min_visible_bbox_fraction: float = Field(default=0.70, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "SamplingConfig":
        if len(self.instances_per_image) != 2 or self.instances_per_image[0] < 0 or self.instances_per_image[0] > self.instances_per_image[1]:
            raise ValueError("instances_per_image must be an ordered non-negative range")
        _ordered_range(self.foreground_size, "foreground_size", 0.001)
        return self


class CameraConfig(StrictModel):
    crop_scale: tuple[float, float] = (1.0, 1.0)
    center_jitter_x: tuple[float, float] = (0.0, 0.0)
    center_jitter_y: tuple[float, float] = (0.0, 0.0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "CameraConfig":
        _ordered_range(self.crop_scale, "crop_scale", 0.1)
        _ordered_range(self.center_jitter_x, "center_jitter_x")
        _ordered_range(self.center_jitter_y, "center_jitter_y")
        return self


class PerspectiveConfig(StrictModel):
    probability: float = Field(default=0.25, ge=0.0, le=1.0)
    corner_offset_x: tuple[float, float] = (-0.02, 0.02)
    corner_offset_y: tuple[float, float] = (-0.02, 0.02)
    min_area_fraction: float = Field(default=0.75, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "PerspectiveConfig":
        _ordered_range(self.corner_offset_x, "corner_offset_x")
        _ordered_range(self.corner_offset_y, "corner_offset_y")
        return self


class BackgroundAffineConfig(StrictModel):
    rotation_degrees: tuple[float, float] = (0.0, 0.0)
    scale: tuple[float, float] = (1.0, 1.0)
    translation_x: tuple[float, float] = (0.0, 0.0)
    translation_y: tuple[float, float] = (0.0, 0.0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "BackgroundAffineConfig":
        _ordered_range(self.rotation_degrees, "rotation_degrees")
        _ordered_range(self.scale, "scale", 0.01)
        _ordered_range(self.translation_x, "translation_x")
        _ordered_range(self.translation_y, "translation_y")
        return self


class EnvironmentalShadeConfig(StrictModel):
    """Bounded qualitative scene-wide shade; does not simulate contact shadows."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.7, ge=0, le=1)
    strength: tuple[float, float] = (0.12, 0.4)
    radius_fraction: tuple[float, float] = (0.12, 0.45)

    @model_validator(mode="after")
    def validate_ranges(self):
        _ordered_range(self.strength, "shade.strength", 0)
        _ordered_range(self.radius_fraction, "shade.radius_fraction", .04)
        if self.strength[1] > .8 or self.radius_fraction[1] > 1.2:
            raise ValueError("Shade limits: strength<=.8, radius_fraction<=1.2")
        return self


ShadeStrength = Annotated[float, Field(ge=0, le=.8)]
ShadeWidth = Annotated[float, Field(ge=.01, le=1.5)]
ShadeSoftness = Annotated[float, Field(ge=0, le=.5)]
ShadeOffset = Annotated[float, Field(ge=-1, le=1)]
ShadeAngle = Annotated[float, Field(ge=-360, le=360)]


class DirectionalShadeConfig(StrictModel):
    """Qualitative scene-plane slab; range ordering is enforced at runtime."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.7, ge=0, le=1)
    strength: tuple[ShadeStrength, ShadeStrength] = (0.2, 0.5)
    width: tuple[ShadeWidth, ShadeWidth] = (0.15, 0.4)
    softness: tuple[ShadeSoftness, ShadeSoftness] = (0.01, 0.08)
    offset: tuple[ShadeOffset, ShadeOffset] = (-0.3, 0.3)
    angle_degrees: tuple[ShadeAngle, ShadeAngle] = (0., 360.)
    shape: Literal["band", "rectangle", "ellipse", "wall", "mixed"] = "band"
    shape_weights: tuple[float, float, float, float] = (1., 1., 1., 1.)
    length: tuple[ShadeWidth, ShadeWidth] = (0.3, 1.0)
    longitudinal_offset: tuple[ShadeOffset, ShadeOffset] = (-0.3, 0.3)

    @model_serializer(mode="wrap")
    def serialize_shape(self, handler, info):
        result = handler(self)
        if isinstance(info.context, dict) and info.context.get("preserve_inline_shade"):
            return result
        if self.shape != "mixed":
            result.pop("shape_weights", None)
        if self.shape == "band":
            for key in ("shape", "length", "longitudinal_offset"):
                result.pop(key, None)
        return result

    @model_validator(mode="after")
    def validate_ranges(self):
        if any(x < 0 for x in self.shape_weights) or sum(self.shape_weights) <= 0:
            raise ValueError("shape_weights must be nonnegative with a positive sum")
        _ordered_range(self.strength, "directional_shade.strength")
        _ordered_range(self.width, "directional_shade.width")
        _ordered_range(self.softness, "directional_shade.softness")
        _ordered_range(self.offset, "directional_shade.offset")
        _ordered_range(self.angle_degrees, "directional_shade.angle_degrees")
        _ordered_range(self.length, "directional_shade.length")
        _ordered_range(self.longitudinal_offset, "directional_shade.longitudinal_offset")
        return self


class SceneLightingConfig(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.8, ge=0, le=1)
    gain: tuple[float, float] = (0.85, 1.10)
    gradient: tuple[float, float] = (0.05, 0.25)
    tint: float = Field(default=0.025, ge=0, le=0.1)
    source_assumption: Literal["unknown", "baked", "unlit-approximation"] = "unknown"
    shade: EnvironmentalShadeConfig | None = None
    directional_shade: DirectionalShadeConfig | None = None

    @model_serializer(mode="wrap")
    def serialize_omitted_shade(self, handler, info):
        result = handler(self)
        preserve_disabled = isinstance(info.context, dict) and (
            info.context.get("preserve_disabled_shade") or info.context.get("preserve_inline_shade")
        )
        if self.shade is None or (not preserve_disabled and (self.shade.probability == 0 or self.shade.strength[1] == 0)):
            result.pop('shade', None)
        if self.directional_shade is None or (not preserve_disabled and (self.directional_shade.probability == 0 or self.directional_shade.strength[1] == 0)):
            result.pop('directional_shade', None)
        return result

    @model_validator(mode="after")
    def validate_ranges(self):
        _ordered_range(self.gain, "gain", 0.1)
        _ordered_range(self.gradient, "gradient", 0.)
        if self.gain[1] > 2 or self.gradient[1] > 1:
            raise ValueError("Lighting gain <=2 and gradient <=1 are required")
        return self


class ForegroundContextConfig(StrictModel):
    """Optional local background-guided foreground color adaptation."""
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.5, ge=0, le=1)
    strength: tuple[float, float] = (0.15, 0.35)
    radius_fraction: float = Field(default=0.08, ge=0, le=0.5)
    max_brightness_shift: float = Field(default=0.08, ge=0, le=1)
    max_color_shift: float = Field(default=0.04, ge=0, le=1)

    @model_validator(mode="after")
    def validate_range(self):
        _ordered_range(self.strength, "foreground_context.strength", 0.)
        if self.strength[1] > 2:
            raise ValueError("foreground_context.strength must be <=2")
        return self


class SceneOcclusionConfig(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.6, ge=0, le=1)
    kind: Literal["blade", "debris", "mixed"] = "mixed"
    count: tuple[int, int] = (6, 18)
    length_fraction: tuple[float, float] = (0.04, 0.22)
    width_fraction: tuple[float, float] = (0.005, 0.025)
    opacity: tuple[float, float] = (1., 1.)
    min_visible_support: float = Field(default=0.25, ge=0, le=1)
    visibility_policy: Literal["legacy", "reject-visible-below-floor"] = "legacy"

    @model_validator(mode="after")
    def validate_ranges(self):
        _ordered_range(self.count, "count", 0)
        _ordered_range(self.length_fraction, "length_fraction", .001)
        _ordered_range(self.width_fraction, "width_fraction", .001)
        _ordered_range(self.opacity, "opacity", .1)
        if self.count[1] > 64 or self.length_fraction[1] > 1.2 or self.width_fraction[1] > .3 or self.opacity[1] > 1:
            raise ValueError("Occlusion limits: count<=64, length<=1.2, width<=.3, opacity<=1")
        return self


class SceneDistractorConfig(StrictModel):
    """Unlabeled flat objects on the ground: moderately similar to targets, never a copy of one."""
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    probability: float = Field(default=0.6, ge=0, le=1)
    kinds: tuple[Literal["sign", "box", "lid", "marking"], ...] = Field(
        default=("sign", "box", "lid", "marking"), min_length=1)
    count: tuple[int, int] = (1, 4)
    size_fraction: tuple[float, float] = (0.05, 0.3)
    aspect: tuple[float, float] = (0.5, 1.0)
    clearance: float = Field(default=0.01, ge=0, le=0.5)
    shade: float = Field(default=0.2, ge=0, le=0.5)

    @model_validator(mode="after")
    def validate_ranges(self):
        _ordered_range(self.count, "count", 1)
        _ordered_range(self.size_fraction, "size_fraction", .005)
        _ordered_range(self.aspect, "aspect", .1)
        if len(set(self.kinds)) != len(self.kinds):
            raise ValueError("Distractor kinds must be unique")
        if self.count[1] > 16 or self.size_fraction[1] > 1 or self.aspect[1] > 1:
            raise ValueError("Distractor limits: count<=16, size_fraction<=1, aspect<=1")
        return self


class SurfaceWearConfig(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    fade: float = Field(default=0.06, ge=0, le=0.6)
    dirt: float = Field(default=0.18, ge=0, le=0.8)
    scratches: float = Field(default=0.12, ge=0, le=0.8)
    marks: int = Field(default=12, ge=0, le=64)
    scratch_width: float = Field(default=0.002, gt=0, le=0.03)


class SceneConfig(StrictModel):
    compositing: Literal["legacy", "linear-srgb"] = "legacy"
    foreground_resampling: Literal["legacy", "premultiplied"] = "legacy"
    foreground_context: ForegroundContextConfig | None = None
    canvas_scale: float = Field(default=2.0, ge=1.25)
    camera: CameraConfig = Field(default_factory=CameraConfig)
    perspective: PerspectiveConfig = Field(default_factory=PerspectiveConfig)
    background_affine: BackgroundAffineConfig = Field(default_factory=BackgroundAffineConfig)
    lighting: SceneLightingConfig | None = None
    occlusion: SceneOcclusionConfig | None = None
    distractors: SceneDistractorConfig | None = None

    @model_serializer(mode="wrap")
    def serialize_optional_context(self, handler):
        result = handler(self)
        if self.foreground_context is None:
            result.pop("foreground_context", None)
        if self.distractors is None:
            result.pop("distractors", None)
        return result


class TransformSpec(StrictModel):
    id: str | None = Field(default=None, min_length=1, pattern=r"^[A-Za-z][A-Za-z0-9._-]*$")
    type: str = Field(min_length=1)
    probability: float = Field(default=1.0, ge=0.0, le=1.0)
    params: dict[str, Any] = Field(default_factory=dict)


class AppearanceConfig(StrictModel):
    background: tuple[TransformSpec, ...] = ()
    foreground: tuple[TransformSpec, ...] = ()
    final: tuple[TransformSpec, ...] = ()


class BackgroundSynthesisConfig(StrictModel):
    recipe_file: str
    recipe_weights: dict[str, float]

    @model_validator(mode="after")
    def validate_weights(self) -> "BackgroundSynthesisConfig":
        if not self.recipe_weights or any(weight < 0 for weight in self.recipe_weights.values()) or not any(weight > 0 for weight in self.recipe_weights.values()):
            raise ValueError("recipe_weights must contain at least one positive, non-negative weight")
        return self


class TelemetryConfig(StrictModel):
    refresh_hz: float = Field(default=3.0, ge=0.5, le=10.0)
    resource_sampling: Literal["continuous", "off"] = "continuous"
    resource_interval_seconds: float = Field(default=1.0, ge=0.25)
    plain_interval_seconds: float = Field(default=5.0, ge=0.5)


class ReportConfig(StrictModel):
    qa_samples: int = Field(default=16, ge=0)


class ExecutionConfig(StrictModel):
    workers: int | Literal["auto"] = 1
    cpu_budget: int | None = Field(default=None, ge=1)
    ram_budget_mb: int | None = Field(default=None, ge=256)
    native_threads: int | None = Field(default=None, ge=1)
    max_in_flight: int | None = Field(default=None, ge=1)
    decoded_cache_mb: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_workers(self) -> "ExecutionConfig":
        if isinstance(self.workers, int) and self.workers < 1:
            raise ValueError("workers must be auto or an integer >= 1")
        return self


class RunInline(StrictModel):
    label: str | None = Field(default=None, min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    tags: tuple[str, ...] | None = None
    num_images: int | None = Field(default=None, ge=1)
    seed: int | None = None
    negative_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    max_candidate_attempts: int | None = Field(default=None, ge=1)
    max_wall_seconds: float | None = Field(default=None, gt=0)
    max_rejection_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class OutputInline(StrictModel):
    image_size: tuple[int, int] | None = None
    image_format: Literal["jpg", "jpeg", "png"] | None = None
    jpeg_quality: int | None = Field(default=None, ge=1, le=100)


class SamplingInline(StrictModel):
    count_policy: Literal["best-effort", "require-count"] | None = None
    instances_per_image: tuple[int, int] | None = None
    foreground_size: tuple[float, float] | None = None
    bbox_spacing: float | None = Field(default=None, ge=0.0)
    placement_attempts: int | None = Field(default=None, ge=1)
    min_visible_bbox_fraction: float | None = Field(default=None, gt=0.0, le=1.0)


class CameraInline(StrictModel):
    crop_scale: tuple[float, float] | None = None
    center_jitter_x: tuple[float, float] | None = None
    center_jitter_y: tuple[float, float] | None = None


class PerspectiveInline(StrictModel):
    probability: float | None = Field(default=None, ge=0.0, le=1.0)
    corner_offset_x: tuple[float, float] | None = None
    corner_offset_y: tuple[float, float] | None = None
    min_area_fraction: float | None = Field(default=None, gt=0.0, le=1.0)


class BackgroundAffineInline(StrictModel):
    rotation_degrees: tuple[float, float] | None = None
    scale: tuple[float, float] | None = None
    translation_x: tuple[float, float] | None = None
    translation_y: tuple[float, float] | None = None


class SceneInline(StrictModel):
    compositing: Literal["legacy", "linear-srgb"] | None = None
    foreground_resampling: Literal["legacy", "premultiplied"] | None = None
    foreground_context: ForegroundContextConfig | None = None
    canvas_scale: float | None = Field(default=None, ge=1.25)
    camera: CameraInline | None = None
    perspective: PerspectiveInline | None = None
    background_affine: BackgroundAffineInline | None = None
    lighting: SceneLightingConfig | None = None
    occlusion: SceneOcclusionConfig | None = None
    distractors: SceneDistractorConfig | None = None


class BackgroundRecipesInline(StrictModel):
    recipe_file: str | None = None


class BackgroundMixingInline(StrictModel):
    recipe_weights: dict[str, float] | None = None


class ExecutionInline(StrictModel):
    workers: int | Literal["auto"] | None = None
    cpu_budget: int | None = Field(default=None, ge=1)
    ram_budget_mb: int | None = Field(default=None, ge=256)
    native_threads: int | None = Field(default=None, ge=1)
    max_in_flight: int | None = Field(default=None, ge=1)
    decoded_cache_mb: int | None = Field(default=None, ge=0)


class TelemetryInline(StrictModel):
    refresh_hz: float | None = Field(default=None, ge=0.5, le=10.0)
    resource_sampling: Literal["continuous", "off"] | None = None
    resource_interval_seconds: float | None = Field(default=None, ge=0.25)
    plain_interval_seconds: float | None = Field(default=None, ge=0.5)


class ReportInline(StrictModel):
    qa_samples: int | None = Field(default=None, ge=0)


class ComposerInline(StrictModel):
    run: RunInline | None = None
    assets: AssetsConfig | None = None
    output: OutputInline | None = None
    sampling: SamplingInline | None = None
    scene: SceneInline | None = None
    background_recipes: BackgroundRecipesInline | None = None
    background_mixing: BackgroundMixingInline | None = None
    execution: ExecutionInline | None = None
    telemetry: TelemetryInline | None = None
    reporting: ReportInline | None = None


class GenerationProfile(StrictModel):
    schema_version: Literal[2]
    family: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    run: RunConfig
    assets: AssetsConfig
    output: OutputConfig = Field(default_factory=OutputConfig)
    sampling: SamplingConfig = Field(default_factory=SamplingConfig)
    scene: SceneConfig = Field(default_factory=SceneConfig)
    background_synthesis: BackgroundSynthesisConfig
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)


class AppearanceSelection(StrictModel):
    preset: str = "builtin:appearance/realistic-heavy"
    background: tuple[str, ...] = ()
    foreground: tuple[str, ...] = ()
    final: tuple[str, ...] = ()
    inline: AppearanceConfig = Field(default_factory=AppearanceConfig)


class GenerationComposer(StrictModel):
    schema_version: Literal[2]
    family: str
    run: str
    assets: str
    output: str
    sampling: str
    scene: str
    background_recipes: str
    background_mixing: str
    appearance: AppearanceSelection = Field(default_factory=AppearanceSelection)
    execution: str
    telemetry: str
    reporting: str
    inline: ComposerInline = Field(default_factory=ComposerInline)


class ProfileBundle(StrictModel):
    schema_version: Literal[1]
    subject: str
    extends: tuple[str, ...] = ()
    value: dict[str, Any]


class ProfileMetadata(StrictModel):
    schema_version: Literal[1]
    id: str
    subject: str
    status: Literal["standard", "fast", "heavy", "diagnostic", "stress", "experimental", "local"]
    compatible_families: tuple[str, ...] = ()
    intents: tuple[str, ...] = ()
    performance_risk: Literal["none", "informational", "confirmation"] = "none"
    warning_codes: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    scaling_drivers: tuple[str, ...] = ()


class ClassMappingRule(StrictModel):
    pattern: str
    class_template: str


class RotationPolicy(StrictModel):
    mode: Literal["square", "circle"] = "square"
    angle_degrees: tuple[float, float] = (-180.0, 180.0)
    probability: float = Field(default=1.0, ge=0.0, le=1.0)


class AnnotationPolicy(StrictModel):
    # Half coverage: lower values count faint antialiased edges and make boxes about half a pixel loose per side.
    alpha_threshold: int = Field(default=127, ge=0, le=254)
    default_mask_semantics: Literal["visible", "full"] = "visible"


class FamilyDefinition(StrictModel):
    schema_version: Literal[1]
    name: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    classes: tuple[str, ...]
    # By default a class is the first folder, or the file name for artwork without a folder.
    class_mapping: tuple[ClassMappingRule, ...] = Field(
        default=(ClassMappingRule(pattern=r"^(?P<class_name>[^/]+)(?:/.+)?$", class_template="{class_name}"),),
        min_length=1,
    )
    rotation: RotationPolicy = Field(default_factory=RotationPolicy)
    annotation: AnnotationPolicy = Field(default_factory=AnnotationPolicy)

    @model_validator(mode="after")
    def validate_classes(self) -> "FamilyDefinition":
        if not self.classes or len(set(self.classes)) != len(self.classes):
            raise ValueError("family classes must be non-empty and unique")
        return self


RecipeOp = Literal[
    "sample_asset",
    "texture_map",
    "resize_crop",
    "colorspace_convert",
    "channel_extract",
    "channel_compose",
    "palette_transfer",
    "mask_normalize",
    "linear_blend",
    "multiband_blend",
    "displace",
]


class RecipeNode(StrictModel):
    id: str = Field(min_length=1, pattern=r"^[A-Za-z_][A-Za-z0-9_-]*$")
    op: RecipeOp
    inputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)


class BackgroundRecipe(StrictModel):
    version: int = Field(default=1, ge=1)
    experimental: bool = False
    tileable: bool = False
    allowed_cross_group_pairs: tuple[tuple[str, str], ...] = ()
    nodes: tuple[RecipeNode, ...]
    output: str

    @model_validator(mode="after")
    def validate_graph(self) -> "BackgroundRecipe":
        required_inputs = {
            "texture_map": {"image"},
            "sample_asset": set(),
            "resize_crop": {"image"},
            "colorspace_convert": {"image"},
            "channel_extract": {"image"},
            "channel_compose": {"channel_0", "channel_1", "channel_2"},
            "palette_transfer": {"image", "palette"},
            "mask_normalize": {"mask"},
            "linear_blend": {"first", "second", "mask"},
            "multiband_blend": {"first", "second", "mask"},
            "displace": {"image", "map_x", "map_y"},
        }
        allowed_params = {
            "texture_map": {"repeats_x", "repeats_y", "rotation_degrees", "offset_x", "offset_y"},
            "sample_asset": {"group", "same_group_as", "distinct_from", "role"},
            "resize_crop": set(),
            "colorspace_convert": {"from", "to"},
            "channel_extract": {"color_space", "channel"},
            "channel_compose": {"color_space"},
            "palette_transfer": {"strength"},
            "mask_normalize": {"percentiles", "invert", "gamma", "curve", "threshold", "blur_fraction"},
            "linear_blend": set(),
            "multiband_blend": {"levels"},
            "displace": {"amplitude_fraction", "blur_fraction"},
        }
        input_types = {
            "texture_map": {"image": {"asset", "image"}},
            "resize_crop": {"image": {"asset", "image"}},
            "colorspace_convert": {"image": {"image"}},
            "channel_extract": {"image": {"image"}},
            "channel_compose": {"channel_0": {"scalar"}, "channel_1": {"scalar"}, "channel_2": {"scalar"}},
            "palette_transfer": {"image": {"image"}, "palette": {"image"}},
            "mask_normalize": {"mask": {"scalar"}},
            "linear_blend": {"first": {"image"}, "second": {"image"}, "mask": {"scalar"}},
            "multiband_blend": {"first": {"image"}, "second": {"image"}, "mask": {"scalar"}},
            "displace": {"image": {"image"}, "map_x": {"scalar"}, "map_y": {"scalar"}},
        }
        output_types = {
            "texture_map": "image",
            "sample_asset": "asset",
            "resize_crop": "image",
            "colorspace_convert": "image",
            "channel_extract": "scalar",
            "channel_compose": "image",
            "palette_transfer": "image",
            "mask_normalize": "scalar",
            "linear_blend": "image",
            "multiband_blend": "image",
            "displace": "image",
        }
        seen: set[str] = set()
        node_types: dict[str, str] = {}
        for node in self.nodes:
            if node.id in seen:
                raise ValueError(f"duplicate recipe node id: {node.id}")
            missing = set(node.inputs.values()) - seen
            if missing:
                raise ValueError(f"recipe node {node.id} references later or unknown nodes: {sorted(missing)}")
            expected = required_inputs[node.op]
            if set(node.inputs) != expected:
                raise ValueError(f"recipe node {node.id} inputs must be exactly {sorted(expected)}")
            for input_name, reference in node.inputs.items():
                actual_type = node_types[reference]
                if actual_type not in input_types[node.op][input_name]:
                    raise ValueError(
                        f"recipe node {node.id} input {input_name} expects {sorted(input_types[node.op][input_name])}, "
                        f"got {actual_type} from {reference}"
                    )
            unknown_params = set(node.params) - allowed_params[node.op]
            if unknown_params:
                raise ValueError(f"recipe node {node.id} has unsupported parameters: {sorted(unknown_params)}")
            if node.op == "texture_map":
                for key, value in node.params.items():
                    values = value if isinstance(value, (list, tuple)) else (value,)
                    if len(values) not in {1, 2} or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in values):
                        raise ValueError(f"Texture parameter {key} must be finite scalar or ordered range")
                    if len(values) == 2 and values[0] > values[1]:
                        raise ValueError(f"Texture range {key} must be ordered")
                    if key.startswith("repeats") and min(values) <= 0:
                        raise ValueError("Texture repetition must be positive")
            for reference in [node.params.get("same_group_as"), *node.params.get("distinct_from", [])]:
                if reference is not None and str(reference) not in seen:
                    raise ValueError(f"recipe node {node.id} parameter references later or unknown node: {reference}")
            color_space = node.params.get("color_space")
            if color_space is not None and str(color_space).lower() not in {"rgb", "lab", "hsv"}:
                raise ValueError(f"recipe node {node.id} has unsupported color_space {color_space}")
            if node.op == "colorspace_convert":
                for key in ("from", "to"):
                    if str(node.params.get(key, "RGB")).lower() not in {"rgb", "lab", "hsv"}:
                        raise ValueError(f"recipe node {node.id} has unsupported {key} color space")
            if node.op == "channel_extract" and int(node.params.get("channel", 0)) not in {0, 1, 2}:
                raise ValueError(f"recipe node {node.id} channel must be 0, 1, or 2")
            seen.add(node.id)
            node_types[node.id] = output_types[node.op]
        if self.output not in seen:
            raise ValueError(f"recipe output references unknown node: {self.output}")
        return self


class RecipeCatalog(StrictModel):
    schema_version: Literal[1]
    recipes: dict[str, BackgroundRecipe]


class BackgroundCatalogEntry(StrictModel):
    path: str
    aliases: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    excluded: bool = False
    seamless: bool | None = None
    texture_kind: Literal["micro", "structured"] | None = None
    approved_roles: tuple[str, ...] = ()
    material_id: str | None = None


class BackgroundCatalogMetadata(StrictModel):
    schema_version: Literal[1]
    assets: tuple[BackgroundCatalogEntry, ...] = ()


class VariantCatalog(StrictModel):
    schema_version: Literal[1]
    variants: dict[str, dict[str, Any]]

    @model_validator(mode="after")
    def validate_variants(self) -> "VariantCatalog":
        if not self.variants:
            raise ValueError("variant catalog must contain at least one named variant")
        return self


class ResolvedProfile(StrictModel):
    profile: GenerationProfile
    family: FamilyDefinition
    recipes: RecipeCatalog
    config_path: Path
    recipe_path: Path
    contract_hash: str
    source_hashes: dict[str, str] = Field(default_factory=dict)
    reference_graph: dict[str, Any] = Field(default_factory=dict)
    profile_metadata: tuple[dict[str, Any], ...] = ()
    applied_overrides: dict[str, Any] = Field(default_factory=dict)
