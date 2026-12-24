# Dataset Generator M1 Normative Specification

Composer schema v2 is a clean generation break. Earlier pools remain readable for audit, comparison,
and export, but cannot be resumed. `CONTEXT.md` defines canonical terminology.

Installed declarative families are discovered from validated definitions. Maintained tasks are landing,
manometro and landing-pad. The `landing-pad` task labels the full opaque panel for two canonical
classes (`0: landing_base` for the square `landing-base.png` design and `1: takeoff_base` for the
rectangular `takeoff-base.png` design), preserving aspect ratios and source design identity. Empty
`compatible_families` metadata means a reusable profile has no family restriction; explicit lists are enforced.

### Landing-pad two-class migration

`landing-pad` foreground mapping accepts exact stems (`landing-base` / `landing_base`,
`takeoff-base` / `takeoff_base`) or class subdirectories (`landing-base/...` / `landing_base/...`,
`takeoff-base/...` / `takeoff_base/...`) and rejects unknown filenames or missing declared classes
before generation. Standard planar generation, pool evidence, YOLO detection/segmentation exports
(`names: {0: landing_base, 1: takeoff_base}`), and offline evaluation preserve canonical class IDs
and source designs (`landing` and `manometro` remain unchanged). Historical one-class `landing-pad`
pools (`classes: ["pad"]`), exports, and reference manifests remain readable for `run inspect`,
`compare`, `evaluate prepare`/`score`, and separate `export` (`0: pad`), but cannot resume under the
two-class contract (generate a fresh pool), cannot be mixed with two-class `landing-pad` pools in
a single `export` destination, and cannot be compared across mismatched category catalogs in
`evaluate compare`.

Sampling `count_policy` defaults to `best-effort`. `require-count` rejects incomplete candidates and
uses the same bounded candidate retries, without silent fallback. Each candidate samples its own target;
retries may therefore bias accepted count/scale distributions. Inspect requested versus retained counts.
The new pad starter distribution is explicitly uncalibrated. Current geometry/spacing policy is unchanged.

## 1. Public commands

`partition --config COMPOSER --policy asset-disjoint|background-disjoint --splits ... --output-file MANIFEST`
analyzes source support before rendering. See SOURCE_PARTITIONS.md. A composer may select
`inline.assets.partition: {manifest_file: FILE, split: train}` while retaining its asset roots.
The manifest digest and selected split are captured in pool evidence. Background-disjoint allows
shared foreground artwork and isolates background content/known material groups. Export validates
actual source lineage and preserves pre-generation assignments; it never silently changes the policy.

The stable command surface is:

```text
start [--config COMPOSER]
catalog list
catalog show PROFILE-REFERENCE [--config COMPOSER]
catalog promote --config COMPOSER --stage background|foreground|final --id ID
configure --family landing-pad|landing|manometro|FAMILY.yaml --output COMPOSER
resolve --config COMPOSER [--overrides FILE] [--set PATH=VALUE...]
validate --config COMPOSER
preview scenes --config COMPOSER [--variants VARIANTS] --samples N --output-dir DIR
preview backgrounds --config COMPOSER --samples-per-recipe N --output-dir DIR
generate --config COMPOSER [--num-images N] --output-dir DIR [--resume] [--workers auto|N] [--qa-samples N]
run status|inspect|pause|continue|stop OUTPUT_DIR
experiment augmentations --config COMPOSER --output-dir DIR [--matrix MATRIX] [--warmups N] [--samples N] [--include-stress]
experiment placement --config COMPOSER --samples N --qa-samples N --output-dir DIR
benchmark --config COMPOSER --output-dir DIR [--samples N] [--warmup N]
compare --left ARTIFACT --right ARTIFACT --output-dir DIR
preflight --config COMPOSER --output-dir DIR [--workers auto|N]
partition | evaluate prepare|score|compare | reference | materials | execution (see their guides or --help)
export --pool DIR [--pool DIR...] --format yolo --strategy random|stratified|asset-disjoint --splits ... [--analyze-only] [--allow-empty-splits] [--output-dir DIR]
```

`start` is an interactive orchestration interface over the same atomic contracts. It discovers composers,
saves edits, prepares once, requires final approval, delegates generation, and renders persistent results.
It refuses non-TTY use with equivalent atomic-command guidance.

Every atomic leaf command accepts `--display auto|live|full|plain|quiet` and `--output-format human|json`. `auto` selects a full-screen Rich display for sufficiently large interactive terminals, an inline Live display for smaller terminals, and plain output otherwise. JSON disables generation display and emits exactly one versioned result or error document. Rich follows normal terminal and `NO_COLOR` behavior.

`num_images`, `qa_samples`, and `execution.workers` are ordinary declared leaf overrides. New composers
for landing and landing-pad select `coherent-varied` scene and `coherent-balanced-scaled` appearance
when no appearance is supplied. Manometro uses `standard` scene and `foreground-varied` appearance
by default. Explicit appearance at creation pairs with `standard` scene. Loading a saved composer
continues to resolve omitted appearance to `realistic-heavy`. The resolved profiles participate in
the contract hash.
Scene previews use named variant YAML overlays. Augmentation matrix files are strict appearance-only
contracts and fail before artifacts are created if they attempt to change geometry or sources.

## 2. Typed contracts

Pydantic v2 models in `src/dataset_generator_m1/models.py` are executable sources of truth. All models forbid unknown fields and are immutable. YAML loading rejects duplicate keys. Generated schemas live in `docs/schema/`.

A composer selects complete typed profiles:

```yaml
schema_version: 2
family: builtin:family/landing
run: builtin:run/landing-standard
assets: builtin:assets/landing
output: builtin:output/standard
sampling: builtin:sampling/landing-standard
scene: builtin:scene/standard
background_recipes: builtin:background_recipes/standard
background_mixing: builtin:background_mixing/standard
appearance: {preset: builtin:appearance/realistic-heavy}
execution: builtin:execution/standard
telemetry: builtin:telemetry/standard
reporting: builtin:reporting/standard
```

References may be built-in IDs, workspace IDs, or paths relative to the composer. Built-in bundles
contain `profile.yaml`, `metadata.json`, and `README.md`. Singleton subjects resolve one complete
profile; appearance resolves one preset plus ordered stage profiles and strict inline effects. A composer
may also provide modeled partial inline values for run, assets, output, sampling, scene, background recipes,
background mixing, execution, telemetry, and reporting. These values are schema-checked before they are applied;
generic untyped YAML deep merging is not part of the composer interface.

Dimensions are always `[width, height]`. Scene/camera values are normalized fractions unless a field
explicitly names pixels or degrees. Appearance transforms are ordered `{id, type, probability, params}`
records and must exist with the given signature in the installed Albumentations version. Stable IDs
are required by controlled studies and shipped profiles.

A family definition supplies an ordered class catalog, ordered regex mapping rules, and its rotation policy. It is either packaged (`builtin:family/NAME`) or a user YAML file that the composer names by path; only `schema_version`, `name` and `classes` are required. The default rule maps artwork to its first folder, or to its file name without a folder. Users cannot reuse a packaged family name. The definition, not its location, participates in the generation identity. Every decoded foreground must match exactly one rule and one declared class. Background and foreground sampling support group and per-asset weights; configured and observed distributions are audit output.

## 3. Resolution and catalog validation

Composer resolution loads every referenced profile, family definition, recipe catalog, profile
metadata, and declared overrides into one immutable contract hash. The run records its reference graph,
source hashes, profile metadata, and overrides. Validation must fail before generation on schema errors,
unsupported transforms, invalid references or recipes, missing roots, decode failures, ambiguous class
mappings, empty classes, or zero effective weights.

Precedence is referenced profiles, composer inline values, an optional override file, declared common CLI
options, and repeated typed `--set` leaves. Later `--set` values win. Override files participate in source
hashes; applied leaves are retained in the resolved contract and run manifest. Unknown paths, mapping-valued
`--set`, and invalid final types fail before output creation. See [CONFIGURATION.md](CONFIGURATION.md).

The asset catalog records collision-safe logical paths, dimensions, mode, SHA-256, a perceptual fingerprint, group, class mapping, and optional background tags, aliases, exclusions, seamlessness, texture kind, and approved recipe roles. Its stable fingerprint participates in resume compatibility. Exact and perceptual duplicate groups are reported as catalog-quality evidence.

## 4. Deterministic scene geometry

The planner owns all choices. Independent streams are derived from `(run_seed, slot, candidate_attempt,
stream_name)` for geometry, foreground selection, recipe selection, negatives, synthesis, and
appearance. The intentional-negative draw is the exception: it always uses attempt 0, so retries keep a
slot empty or non-empty and rejected candidates cannot raise the share of empty images. Inside
appearance, activation and Albumentations parameters use streams derived from the
stage and stable transform ID; background affine and final appearance have separate streams.

For each candidate it:

1. Creates an overscanned scene canvas.
2. Samples an aspect-preserving rectangular camera window with center jitter.
3. Samples one constrained corner-offset homography and rejects non-convex or collapsed quadrilaterals.
4. Samples a background recipe and intentional-negative state.
5. Treats `instances_per_image` as an attempt count and records bounded structured diagnostics for exhausted placement attempts.
6. Samples local asset rotation, size, and placement with configured bbox spacing.

The renderer composes each object-local transform with the same `scene_to_output` matrix used for the background. It warps RGB and alpha through the identical composed transform, rejects invisible or excessively truncated instances, and computes an axis-aligned detection box from final visible coverage at the family alpha threshold. Before compositing, it drops later instances whose transformed alpha support intersects any previously accepted target above the family alpha threshold; weaker edge overlap is permitted. The built-in families count pixels above alpha 127, about half coverage. Lower thresholds include faint edge pixels and make boxes larger than the object. Assets that never reach the family threshold are rejected as empty. It retains full projected coverage and final coverage after environmental occlusion. The default clipped/full transformed-box threshold is `0.70`. Incomplete background coverage is a fatal candidate geometry defect. Non-negative candidates with no accepted objects are rejected and retried.

`sampling.foreground_size` is the object's longest side before rotation, as a fraction of camera width. Transparent margins around the artwork do not count. Rotation belongs to the placement transform, so it cannot change object size, and the family rotation modes `square` and `circle` now behave the same. Placement reserves space from the same size. `sampled_scale` records the sampled fraction.

`asset_to_scene` and `asset_to_output` start from the original artwork file. They use pixel-centre coordinates: the centre of the first pixel is `(0, 0)`. In pools with renderer semantics before `planar-surface-v4`, they start from an already rotated and resized copy, and size was the width of the rotated canvas. A square turned 45° was then about 71% of its intended size. Do not mix pools from before and after this change in one comparison.

Appearance can change pixels but cannot change the plan, scene matrix, or annotations.

Nested placement is not implemented. Its accepted future model is family-declared `typed-mixed`:
`attached-local` composes child and parent transforms, while `projected-contained` independently places
a child inside the parent projected silhouette. See
[Decision 001](decisions/001-typed-nested-placement.md). Landing and manometro currently declare no
nested compatibility and remain flat scenes.

## 5. Background recipes

Recipes are a separate versioned YAML catalog. A profile assigns probabilistic recipe weights; weights are normalized and never enforced as quotas. Each recipe is a curated typed DAG with a version, output node, optional tileability capability, and explicit allowed cross-material group pairs. Arbitrary expressions, Python callables, recursive includes, unknown operators, cycles, and forward references are invalid.

The initial operator set is:

- `sample_asset`
- `resize_crop`
- `colorspace_convert`
- `channel_extract`
- `channel_compose`
- `palette_transfer`
- `mask_normalize`
- `linear_blend`
- `multiband_blend`
- `displace`

Processing uses float32 RGB `[0,1]`. Color-space conversions are explicit. Blend masks are scalar fields; displacement uses separate bounded X/Y fields and OpenCV destination-to-source remapping. Displacement with invalid coordinates or a near-folded Jacobian is rejected. Multiple source slots prefer distinct assets and record audited reuse when constraints force it. Same-material selection is default; a cross-material pair must be named in the recipe allow-list.

Hard failures include invalid output type/shape/range, NaN/Inf, near-constant output, severe clipping, displacement foldover, uncovered pixels, and failed seam validation for a recipe claiming tileability. The initial warning metrics are luminance and chroma spread, saturation, low/high-frequency energy, seam score, clipping, reuse, and cross-group use. Preview artifacts are the calibration surface for future threshold changes.

Every result records recipe ID/version, graph hash, source logical paths and hashes, group/role/reuse, sampled node parameters, node timings, QA, and warnings. Synthesis caching is intentionally absent until benchmark evidence justifies it.

## 6. Telemetry and display

Monotonic high-resolution timing is persisted for planning, synthesis, every recipe node, rendering,
mask encoding/writing, image encoding/writing, and coordinator work represented in the pool. Renderer records include exclusive
background effects/affine/perspective/coverage; foreground decode/effects/rotation/resize/warp/
visibility/composition/annotation; and final effects. Per-effect traces retain applied parameters.
Candidate rejection records retain incurred stage cost. Aggregates include count, total, mean, median,
p90, p95, and p99; run summaries also include throughput, candidate/object/background rejection rates,
top causes, rejection cost, class/group/negative distributions, configured/observed recipe mix, QA
distributions, warnings, and resource peaks.

Preflight estimates time to accepted-output completion. Candidate/render cost remains a secondary
diagnostic; exact-worker production observations use accepted throughput, while cross-worker and
low-sample estimates widen confidence ranges rather than asserting machine-independent budgets.

Accepted sample records retain the sampled scale, rotation, requested object count, stable object-attempt
identity, and output region needed to calculate conditional rejection rates. Rejected object attempts
retain asset/class/group identity, estimated size, blocking counts, a bounded spatial-bin histogram,
the best failed placement, projected/clipped boxes, clipped sides, visibility, region, and rejection
stage. These diagnostics do not participate in scene planning and therefore cannot change geometry or
annotations.

Candidate failures retain any bounded object-attempt diagnostics accumulated before rejection,
including candidates with zero accepted objects. Placement reports keep candidate, object, and stage
denominators separate so rates describe all observed attempts rather than only eventually accepted
samples.

The coordinator owns one Rich `Console`, Live display, logging, pool commits, and ordered JSONL output.
Process workers never print. Live/full display shows accepted and attempted progress, throughput/ETA,
worker/in-flight/queue state, stage p50/p95 bottleneck, rejection causes, recipe mix, and the latest plus
peak process-tree resources. Plain output is periodic and line-oriented; quiet preserves artifacts and
fatal status.

Telemetry profiles declare `resource_sampling: continuous|off` and `resource_interval_seconds`.
The coordinator periodically drains bounded process-tree samples while workers run; counters are bound
when a sample is captured, and monitor shutdown never claims completion while its sampler thread is
still alive.
`continuous` is the default. A coordinator-owned background monitor samples the coordinator, direct
workers, and other descendants independently of sample commits. Sanitized records use monotonic session
elapsed time, aggregate CPU/RSS/process I/O, process counts, and run state; they never include PIDs,
hostnames, usernames, or absolute paths. The monitor uses a bounded buffer. The coordinator drains it to
`metrics.jsonl`; overflow and inaccessible/disappearing-process counts remain visible. Sampling continues
while paused, final samples are flushed for every terminal state, and resume appends a new telemetry
session without rewriting history. `off` is the explicit controlled-comparison opt-out.

The first interrupt stops normal execution, lets the active process-pool shutdown drain completed bounded work, marks the pool interrupted/resumable, and writes a final summary. A second interrupt is allowed to force Python termination. Wall-time and rejection-rate policies are profile fields. Generation consumes the deep preflight contract described in [PREFLIGHT.md](PREFLIGHT.md): validation, conservative free-disk estimation, evidence-backed ETA range, warnings, optional disposable probes, and exact warning receipts. A remaining-space guard still protects an active run.

## 7. Generation pool and resume

Pool layout:

```text
POOL/
  run.json
  samples.jsonl
  rejections.jsonl
  metrics.jsonl
  summary.json
  images/
  masks/             # one safe cropped-alpha archive per sample
  qa/index.html
  state/              # internal atomic commit journal
```

Pool schema v2 is mask-capable by default. `run.json` changes only when a pool grows (its target, generation identity and `growth` list) and contains the resolved profile/family/recipes, run identity, contract and catalog hashes, capabilities, annotation policy, sanitized invocation, preflight result and receipt binding, dependency/schema/generator versions, Git commit/dirty state, and sanitized hardware summary. Usernames, hostnames, environment dumps, and absolute source paths are excluded.

Images and mask archives are atomically replaced before an fsynced per-record commit journal is updated and the readable JSONL stream is appended. Each annotation has a deterministic instance ID referencing cropped uint8 full/visible alpha coverage, with identical semantics deduplicated inside a non-pickle NPZ archive. Archive, array, shape, origin, and hash evidence is inspectable. Resume reconciles JSONL from that journal after a partial append. Names combine a readable run label, zero-padded slot, and stable hash. Resume is permitted when the generation identity (ignoring the image count), catalog, renderer semantics, and pool schema match; the image count may only increase. Resume reads back every committed image and mask archive and regenerates slots whose files are missing or damaged. The original contract hash, run ID and label are kept. Pools without a recorded generation identity require an equal contract hash. Pool-v1 remains inspectable and detection-exportable but cannot resume into v2. Intact completed slots are not regenerated; rejected attempt indices continue deterministically. Summary status is `complete`, `interrupted`, or `failed`.

`control.json` is the atomically replaced desired/actual state record; `control-events.jsonl` is its fsynced audit stream. Pause drains the current bounded work window before the coordinator idles, continue reuses that coordinator, and stop produces an interrupted/resumable pool. Live ETA excludes paused time and begins a fresh measurement window after resume replay. The normative operator workflow is in [RUN_CONTROL.md](RUN_CONTROL.md).

## 8. Preview, benchmark, compare, and export

Scene preview writes one QA pool per variant. A shared seed/slot stream preserves asset choices and normalized random quantiles across variants. Background preview writes samples for every recipe plus source, node timing, QA, warning, and HTML gallery evidence.

Benchmark uses warmups and deterministic plans, separately measuring scene computation, encoding, and writing, and records environment identity. Compare accepts a run, benchmark, preview, or export artifact and writes JSON plus HTML differences.

The augmentation study reuses the production planner, synthesizer, and renderer. It synthesizes one
background per fixture, balances treatment order on one worker, enforces identical geometry/source/
mask/annotation signatures, and records exclusive effect parameters and timings. Its full ignored
bundle contains `study.json`, `measurements.jsonl`, `summary.json`, an image-first HTML report, gallery,
difference views, and a contact sheet. `AtmosphericFog` from the archived `a3dec1f` profile is represented
only by a disclosed `RandomFog` approximation. Timing claims are paired and environment-local; no
cross-machine thresholds are normative.

The placement study reuses normal pool generation and then reads its committed evidence. It writes a
JSON/JSONL summary plus an image-first report, spatial heatmap, and bounded failed-plan overlays. Normal
pools retain compact diagnostics; rejected-plan images exist only in explicit ignored studies. The
study never tunes spacing, attempts, visibility thresholds, or acceptance policy.

Export validates every source pool before creating its destination, merges compatible pools, builds a union class catalog, remaps class IDs, resolves identity and filename collisions, and writes YOLO images, labels, `data.yaml`, and `export.json`. Detection remains the default. `--task segmentation` projects the selected `family|visible|full` exact mask into one measured polygon per instance. The bounded projection targets rasterized IoU `>= 0.995` and absolute area error `<= 1%`; holes and disconnected components produce deterministic best-effort polygons and `complete_with_warnings`, while exact masks remain canonical. Serialized provenance contains logical pool IDs, schema/contract/catalog hashes, and run-manifest hashes, never absolute source-pool paths. Split assignment is deterministic. Export fails before writing when a requested split would be empty, unless `--allow-empty-splits` is given; `data.yaml` names only splits with images.

The deep split-planning module unions samples sharing foreground or synthesized-background sources,
reports connected component sizes, per-class component support, negatives, requested/achievable sample
distributions, and deterministic deviation metrics. It compares hash, greedy sample-balance, and greedy
class-balance assignments. The production policy remains hash assignment. `--analyze-only` requires
`asset-disjoint`, does not require `--output-dir`, and creates no export tree. Normal asset-disjoint
exports embed the same analysis; structural fragility or material imbalance yields
`complete_with_warnings` without changing assignment policy or enforcing quotas.

## 9. Acceptance and non-goals

### Execution and identity

`execution candidates --config COMPOSER --output-dir DIR` writes hardware-informed starting
overrides and a trial matrix; explicit exploratory worker counts retain advisory RAM warnings.
`execution recommend --config COMPOSER --study SUMMARY --output-dir DIR` consumes a complete guarded
study with at least 20 accepted samples and three repetitions per policy. It validates workload,
software/performance implementation, coarse hardware class, immutable source, paired output evidence,
inspection/counters and current headroom. It chooses the fewest workers within a declared tolerance
of the fastest eligible median and writes explicit typed overrides without changing a composer.
The default tolerance is 5%; observed ranges are not formal confidence intervals. See
[EXECUTION_TUNING.md](EXECUTION_TUNING.md) for the portable protocol and evidence limits.

Execution planning is shared by preflight, generation and the production benchmark. CPU/RAM budgets
are advisory planning inputs, while decoded-cache payload bytes and in-flight work counts are bounded.
OpenCV native threads, workers, queue and cache choices are explicit and recorded; they never reduce
visual/annotation quality. The default decoded cache remains disabled. See [EXECUTION.md](EXECUTION.md).

Execution plans include a versioned `memory_estimate` component breakdown and advisory warnings for
missing source dimensions or native-thread oversubscription. Automatic worker selection evaluates the
complete estimated process/workspace/queue/cache memory against its RAM budget and explicit queue
capacity; if no one-worker plan fits, it retains one worker with a warning. Explicit workers are not
silently reduced. Rendering dimensions, distributions and annotation semantics remain unchanged.

Automatic workers use one OpenCV thread per worker unless explicitly configured, and respect usable
CPU affinity where supported even when a requested CPU budget exceeds detected capacity. Explicit
worker/thread policies remain available. Effective native threading participates in timing
fingerprints; usable CPU count participates in the environment class. Configuration and preflight
views show effective workers, native threads, queue, estimated RSS and planning budget, distinguishing
capacity guidance from a measured speed recommendation.

The phase/lifetime memory model uses recipe last-use lifetimes, operation scratch, precision and
per-asset correlated resize geometry, then takes the maximum synthesis/render/evidence phase per
worker. Its versioned breakdown identifies the estimate as an RSS planning upper estimate. PSS/USS
in experimental watchdog output are separate proportional/private physical-memory observations;
missing platform support is explicit, not zero usage.

New run manifests distinguish normalized generation identity from execution/software identity and
exact-file provenance. Equivalent fresh runs can be compared across checkout roots. Resume compares
the generation identity and catalog, as section 7 describes. Prepared runs bind the resolved settings
and preflight result so editing either invalidates reuse. A pool may resume on another machine; identical pixels across library versions are not promised, and version changes are recorded.

### Experimental drone scenarios and materials

The four catalog-visible `drone-*-candidate` appearance bundles are experimental, compatible with
landing and landing-pad, and require explicit selection. Natural and forced comparisons are
documented in [DRONE_PRESETS.md](DRONE_PRESETS.md). They express scenario judgments, not camera
calibration or demonstrated training benefit. Manometro keeps generic baseline regression coverage.

`materials acquire|fetch` retains pinned CC0 colour/data-map bundles with bounded download/extraction,
hash verification and offline reuse. The `texture_map` recipe operator applies periodic planar UV
coordinates before the shared scene homography. Data maps are not sampled as colour backgrounds.
Physical scale remains unknown unless supplied externally; normal/roughness shading is prototype-only.
See [MATERIALS.md](MATERIALS.md).

The test suite covers strict profiles, duplicate keys, shipped examples, asset mappings, geometry/mask boxes, RNG isolation, recipe operators and provenance, telemetry fake clocks and aggregates, CLI JSON/display behavior, atomic pools/resume, process equivalence, and collision-safe export.

### Offline evaluation and reference analysis

`evaluate prepare|score|compare` normalizes COCO or repository pool/export annotations, scores external
COCO boxes/masks with the optional canonical backend, and compares compatible evaluation identities.
Exact visible pool masks are the primary synthetic segmentation reference; exported polygons retain
their explicit fidelity limitations. Known synthetic sources cannot be declared real. Prediction
coverage, dataset and raw/normalized prediction identities, annotation policies and scorer settings
are recorded. Missing conditions and unsupported scores remain unknown/null. No model is executed.

`reference audit|project` reports supplied evidence and image/target observables or checks an explicit
undistorted pinhole projection. It neither estimates deployment parameters nor fits calibration.
Both workflows write offline HTML/JSON with bounded visual artifacts. Input contracts and details:
[EVALUATION.md](EVALUATION.md). Synthetic correctness is not detector accuracy or physical realism.

Pool-v2 stores exact annotation evidence and supports measured YOLO instance-segmentation export. Pool-v1 remains detection-only. Production nested placement (#31), general COCO/RLE export, a GUI, model training/inference, multi-family generation runs, exact recipe quotas, GPU/distributed execution, public Python API stability, legacy migration, and unmeasured caching remain outside the current contract. Continuous process-tree monitoring is implemented and its lifecycle hardening remains tracked separately.

## Experimental planar surface state

Optional typed `scene.lighting` modulates composed surfaces in linear RGB using one scene-coordinate field before final capture effects. Foreground-only native `SurfaceWear` changes normalized local RGB patterns while preserving alpha. Optional `scene.occlusion` projects bounded procedural unlabeled layers through the shared homography, then derives final visible masks and boxes. See `SURFACE_RENDERING.md` for configuration, ordering and physical limits. Defaults remain omitted. Optional `scene.distractors` projects unlabelled flat objects through the shared homography before targets are composited; it changes neither masks nor annotations and records every object in scene evidence. Optional `scene.foreground_context` adjusts projected foreground RGB using nearby unaltered background samples; it preserves alpha, geometry and background pixels, and records per-object random seeds and adjustment evidence. Its restrained and broad candidate configurations are uncalibrated and disabled unless explicitly selected.

Visible support is thresholded visible/full target contribution within the image, separate from frame-clipping bbox fraction. Fully hidden and below-floor annotations and archive entries are removed with typed rejections; accidental empty positives and incomplete require-count candidates are rejected after occlusion. Best-effort retains survivor IDs. The optional occlusion `visibility_policy: reject-visible-below-floor` rejects an entire candidate when a target below the visibility floor still has above-threshold visible support; fully hidden targets may be omitted. The default `legacy` policy retains the historical unlabeled-fragment behavior. Renderer semantics bind contract and run identity: upgrades require fresh pools; old pools remain inspectable/exportable and same-version resume remains supported.

### Opt-in foreground filtering

`scene.foreground_resampling` selects `legacy` (default) or `premultiplied`. Corrected filtering weights
RGB by alpha during rotation, resize and perspective projection; it preserves the historical integer
alpha path, geometry and annotations. Composition remains encoded RGB. Omitted legacy mode keeps
historical strict/normalized identities; nonlegacy mode participates in both and cannot cross-resume.
See `SURFACE_RENDERING.md` and `experiments/alpha-resampling-v1/README.md` for cost and paired evidence.


### Optional physical research harness

The source-checkout workflow in `experiments/blenderproc/README.md` is separate from core generation,
its planar pool and its dependency set. It pins BlenderProc/Blender versions, nominal physical
parameters and source/asset/job identities, applies bounded process-tree resource guards, and exports
canonical COCO full/visible sharp reference-pose geometry to the existing evaluator. Optional YOLO
conversion reports fidelity or whole-format unavailability. Rendering and export share exclusive
study ownership; export freezes the completed dataset. See `REALISM_ROUND_TWO.md` for the scope and
`experiments/blender-pilot-v1/README.md` for evidence and remaining calibration/transfer limits.


The optional harness additionally resolves saved hardware execution profiles through a pinned-runtime
capability probe. Policy data selects CPU/GPU denoising and bounded workers/threads; study resolution,
samples and physical treatments stay explicit. Prepared input identity and immutable resolved execution
identity jointly define a run. Workers receive disjoint jobs under one coordinator and shared guards;
changed hardware/selection or source cannot cross-resume. `bundle` creates verified portable
source/input archives for local/Colab execution without a clone; manifests exclude unrelated workspace
files and credentials. This does not add GPU or distributed execution to the core planar generator.


### Shared surface study controls

The optional host wear-map helper reuses the exact legacy RGB wear fields and produces registered
albedo, linear roughness and qualitative height PNGs with source/configuration hashes. Appearance-only
wear preserves foreground alpha; bump does not change the rigid flat panel silhouette. Independent
pad bump, ground normal/UV, environment and contextual light/caster controls belong to the optional
physical harness. They do not enable new production defaults or a general 3D backend.

Optional `scene.lighting.shade` adds a bounded soft scene-coordinate attenuation field after common
composition and before capture. Its independent random stream leaves geometry and existing lighting
draws unchanged. Disabled inline overrides survive profile merging while omitted/disabled canonical
serialization remains compatible. It is environmental shade approximation, not geometric contact
shadowing or calibrated reflectance. See `SURFACE_RENDERING.md` for bounds and limits.

`REALISM_ROUND_THREE.md` and the saved matrices define the bounded engineering study: exact paired
geometry/masks within each engine, shared source/coverage intent across engines, explicit specialist
and stress roles, conservative restart-safe GPU budget accounting, and a reserved combination review.
The reference offset wraps; reserved combinations are not held-out real captures or globally unseen
layouts. Physical/model-transfer claims and production promotion require later evidence.


### Experimental linear-light composition

`scene.compositing` selects `legacy` (default) or `linear-srgb`. The optional linear mode decodes
sRGB, blends target RGB and projected procedural occluder colors using linear coverage, and encodes
each layer back to 8-bit sRGB. It changes appearance only: sampling, the shared homography, alpha,
full/visible coverage and annotations remain unchanged. Legacy omission preserves its existing
identity and behavior. This mode remains experimental; the initial paired screen and its limits are
recorded in `experiments/camera-environments-v1/README.md`.

Optional `scene.lighting.directional_shade` supplies a deterministic independently
sampled scene-plane band, or explicitly selected finite rectangle or ellipse, with bounded
width, direction, position, attenuation and edge softness. Finite shapes also have bounded
length and longitudinal position. Generated schemas constrain each range endpoint; runtime also
rejects reversed ranges. It affects the composed RGB image through the shared homography,
before capture, without changing masks or annotations. Omission and disabled
configuration retain existing rendering and canonical serialization. It is a
qualitative environmental shade approximation; it does not model physical casters
or contact shadows. See `SURFACE_RENDERING.md` for configuration bounds.
