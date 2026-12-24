# Dataset Generator M1 Roadmap

> **Archived on 2026-12-24.** Kept for history. It does not describe current priorities or status. See the
> [current roadmap](../ROADMAP.md) and [objectives](../OBJECTIVES.md).

The normative current behavior lives in `docs/SPEC.md`. This file orders future work by evidence and
dependency; unchecked items are not promises that current commands already implement them.

## Reading this roadmap

The [study index](../experiments/README.md) distinguishes shipped capabilities, optional experimental
work, and historical stopped or superseded results. [Scene presets](../SCENE_PRESETS.md) describe
visual context independently of annotation families. Remaining real-image calibration, model-transfer
evidence and multi-hardware baselines are open; synthetic screens do not establish production readiness.

### Detector delivery through the first field test

Track the optional training and deployment work on [Project 13](https://github.com/orgs/edra-unb-fga/projects/13)
with the generator. The project's Status describes work underway and Horizon describes
priority. See the [detector guide](../../experiments/detectors/README.md) and
[development screen](../experiments/pi5-v1.md). Check each draft's merge state before
assuming its commands are on main.

- **Now** — #92 protects recovery and evaluation boundaries. #93 adds optional baked
  assets and oriented labels. #94 introduces standalone training receipts, and #97
  covers private recovery. Keep generator installation independent of ML dependencies.
- **Field readiness** — #95 covers Raspberry Pi timing and #96 covers paired labels
  under #59. Measure two fresh calls per frame including empty scenes, sustained
  20 Hz and p99 at most 50 ms over ten minutes. Report every deadline miss and
  thermal throttling. Hardware availability gates measured claims only. Require
  on-pad detection and report off-pad results as a diagnostic.
- **Next** — use the restored inputs for #98 under #64. Compare source mixes with
  frozen splits and equal training budgets. Use #84 for interoperability and #91
  for evidence retention. Preserve compatibility with existing workflows.
- **Later** — use #99 only if device evidence justifies a shared model. Defer a
  general Colab launcher, broader core restructuring and extraction of the training
  package into a separate repository until repeated use demonstrates the need.

### Coherent-profile review and default decisions

The closing review delivered resolution-scaled balanced 2D profiles in PR #89 using a
640-pixel reference and the shorter output dimension. These are provisional
engineering settings, not calibrated motion blur. The broader 2D background
screen and a targeted 640/1280 comparison informed approval of the coordinated
pair for new landing-pad and landing composers. The manometro scaled profile
remains opt-in. The 3D choice remains pending, and the two mixtures' different
natural draws do not establish artifact rates.
The [closing evidence](../experiments/coherent-scene-studies-v1/2026-11-06-scaled-closing.md)
records the one landing target that crossed the visibility threshold between
640px and 1280px. It is a diagnostic for #29. Consolidation is delivered in #89
for #85. The remaining per-family and 3D decisions are tracked in #86 and #87.

The follow-up profile and resource-boundary review is recorded in
[organization and behavior boundaries](../reviews/2026-11-05-organization-and-boundaries.md).
Reconcile study-only versus ordinary-run policies, retain original evidence, and
review each proposed family and 3D default independently. Further work includes
structured plastic texture (#63), signal-dependent capture and reference-based
adaptation (#61), resource monitoring (#90) and experiment retention (#91), and
the separate cross-engine and real-image work (#84, #59 and #64). Do not treat visual preference
as evidence of model improvement or automatically delete local results.

The [coherent-scene evidence index](../experiments/coherent-scene-studies-v1/README.md) now records
the opt-in varied 2D candidates and matched, natural and targeted 3D lighting screens. Conditional
single-spot fill and a main-lamp power cap are configurable in the experimental indoor presets.
The reviewed samples still include pale targets and conspicuous shadows; the revised natural draw
does not validate fill frequency. Review each family and the 3D mixture separately before any
default promotion. Compact source and evidence are in merged PR #89; original galleries and
archives remain local-only.

The merged study prepared opt-in, reviewable indoor, walled-outdoor and open-scene mixtures
and stronger 2D candidates. Ground eligibility belongs to scene profiles; material/wear and light
distributions are provisional. A curated 3D default and each 2D family default require individual
human review before promotion. See the review artifacts and source-revision details for what was
actually evaluated; a candidate or test is not itself a promoted default.

The isolated cross-engine sample contract prototype compares native annotation evidence without
equating 2D alpha coverage with 3D binary masks. Its next step is explicit class mapping, broader
native validation and interchange/version migration design, tracked in [#84](https://github.com/edra-unb-fga/dataset_generator_m1/issues/84). A future optional engine integration
must also settle lifecycle, scheduling, failures, resume, resource accounting, platform installation
and hardware-independent configuration. Maintain a useful standalone BlenderProc path until those
contracts are proven.

Requested-count fulfillment #29 is paused at Next. Retain the paired diagnostic and test for edge bias before changing policy. Background-QA calibration #27 remains
separate. Hardware-class baselines #28, nested placement #31, real-reference and
detector comparisons #59/#61/#64, and remaining lighting/material and occlusion work #62/#63 retain
their separate acceptance criteria. More 2D performance work should begin with paired bottleneck and
memory measurements: candidate opportunities include asset reuse, measured background synthesis cost,
and optional GPU or distributed execution; none is a committed speedup or current capability. True
ground displacement, independent per-map UV transformations, broad world generation and automatic
deletion of experiment data remain deferred.

### Procedural consolidation follow-up

The earlier consolidation delivered reusable `open`, `outdoor` and `indoor` scene presets, explicit sampled
light/caster/material controls and ordinary seeded scene preparation. The
[bounded visual screen](../experiments/procedural-scenes-v1/README.md) establishes execution evidence,
with source-revision limits, rather than calibrated distributions.

The [ground/material screen](../experiments/ground-material-study-v1/README.md) subsequently exercised
independent view-relative mapping, explicit directional sun, coherent UV tangents and controlled
material blends in 24 GPU cells. Coherent and deliberately mismatched modes remain opt-in. It
primarily diversifies ground/context and does not establish better plastic-pad reflections or model
transfer; it identified the following priorities for the coherent-defaults round. That round has
since introduced an opt-in mixture with ground eligibility and member-level treatments; its visual
and default-promotion decisions remain open:

- Bind ground/material eligibility to environment meaning; the generic presets currently accept
  every supplied ground unless `ground_weights` restricts the catalog.
- Refine indoor lamp power, emitter size and placement together, retaining glare cases deliberately
  without making washed-out targets the routine outcome.
- Review outdoor shadows and reflections with varied framing; walls may be outside top-down views,
  and sampled casters need not cast visible shadows on the target.
- Review weighted mixtures and conditional relationships against useful component presets; the
  candidate coordinates member atmosphere and sampled material/wear states, without calibration.

Continue to retain compact decisions and selected evidence through the study index, rather than
promoting one-off diagnostic fixture scripts into defaults. Independent real-data/model evaluation,
calibrated materials and representative coverage remain open under #59 and #61–#64.

## Now

### Practical workflow review stack

- [x] #49 / PR #51: exclusive coordinator ownership and malformed-input safety.
- [x] #50 / PR #53: complete diagnostics, resume telemetry and accepted-output calibration.
- [x] #52 / PR #54: declarative rectangular-pad family, explicit count policy and family discovery.
- [x] #33 / PR #55: pre-generation source feasibility and verified background/content isolation.
- [x] #56 / PR #58: experimental drone screens, pinned colour materials and planar mapping.
- [x] #57 / PR #60: execution budgets, isolated portable production benchmarks and local tuning guidance.

These changes were reviewed, repaired and merged in dependency order on 2026-10-24.
Read docs/PRACTICAL_WORKFLOW.md for acceptance scope. The historical checklist below records earlier
deliveries; the follow-ups above repair acceptance gaps rather than rewriting their historical reports.

- [x] Complete architecture integration and keep schemas, examples, CLI, and generated artifacts aligned.
- [x] Run the controlled heavy-augmentation study for both families and review visual/cost attribution.
- [x] Adopt lean PR, issue, experiment, and Windows correctness workflows without release bureaucracy.
- [x] [#11](https://github.com/edra-unb-fga/dataset_generator_m1/issues/11): deliver schema-v2 composers, typed inline values, reusable profile catalogs, and deterministic override precedence.
- [x] [#12](https://github.com/edra-unb-fga/dataset_generator_m1/issues/12): preserve native and patch-based fog plus realistic, fast, legacy, diagnostic, and stress appearance profiles.
- [x] [#13](https://github.com/edra-unb-fga/dataset_generator_m1/issues/13): deliver performance-aware preflight, local probes, bound warning receipts, and active-time ETA.
- [x] [#14](https://github.com/edra-unb-fga/dataset_generator_m1/issues/14): deliver durable pause/continue/stop/resume control with atomic state and an auditable event log.
- [x] [#15](https://github.com/edra-unb-fga/dataset_generator_m1/issues/15): deliver the guided Rich configuration cockpit, complete effect guidance, and explicit profile promotion.
- [x] [#17](https://github.com/edra-unb-fga/dataset_generator_m1/issues/17): support Python 3.13/3.14 with required fast CI and opt-in full CLI validation.
- [x] [#18](https://github.com/edra-unb-fga/dataset_generator_m1/issues/18): share preparation, calibrate from sanitized production runs, and inspect pool integrity.
- [x] [#19](https://github.com/edra-unb-fga/dataset_generator_m1/issues/19): guide one interactive journey from discovery through persistent results.
- [x] [#23](https://github.com/edra-unb-fga/dataset_generator_m1/issues/23): retain pool-v2 full/visible mask evidence and export measured YOLO instance segmentation.
- [x] [#36](https://github.com/edra-unb-fga/dataset_generator_m1/issues/36): retain complete placement diagnostics before any placement-policy tuning.
- [x] [#37](https://github.com/edra-unb-fga/dataset_generator_m1/issues/37): use content hashes for strict asset-disjoint identity.
- [x] [#38](https://github.com/edra-unb-fga/dataset_generator_m1/issues/38): harden coordinator-owned telemetry polling and monitor shutdown.
- [x] [#39](https://github.com/edra-unb-fga/dataset_generator_m1/issues/39): estimate completion from accepted-output throughput and handle malformed local observations safely.
- [x] [#40](https://github.com/edra-unb-fga/dataset_generator_m1/issues/40): harden composer resolution, guided-start tests, and pool-path inspection.

## Next

- [x] [#3](https://github.com/edra-unb-fga/dataset_generator_m1/issues/3): diagnose landing placement and visibility rejections with spatial and object-level evidence.
- [x] [#24](https://github.com/edra-unb-fga/dataset_generator_m1/issues/24): select the family-declared `typed-mixed` nested-placement model through a retained prototype.
- [x] [#4](https://github.com/edra-unb-fga/dataset_generator_m1/issues/4): measure and expose asset-disjoint split feasibility without changing hash assignment policy. The infeasible reviewed pools motivate [#33](https://github.com/edra-unb-fga/dataset_generator_m1/issues/33), a separate pre-generation source/catalog partitioning study.
- [x] [#6](https://github.com/edra-unb-fga/dataset_generator_m1/issues/6): continuously sample the coordinator, workers, and descendants with bounded auditable telemetry and an explicit opt-out.
- [ ] [#29](https://github.com/edra-unb-fga/dataset_generator_m1/issues/29): improve landing requested-count fulfillment using complete placement evidence without silent policy drift.
- [ ] [#27](https://github.com/edra-unb-fga/dataset_generator_m1/issues/27): calibrate background QA warnings and hard failures after complete placement diagnostics.

### Real reference photos

No independent real photos are available yet. This is the first evidence gap to close after the
[synthetic-only study](../experiments/synthetic-variation-v1.md), in this order:

- [ ] Collect 20–50 photos of a real manometer. Vary needle position, distance, angle and light. No real
  dial photos exist, so dial results currently hold only on synthetic images.
- [ ] Collect pad photos or recordings from new sessions, including shifted print colours, blur, cut-off
  pads and scenes without pads.
- [ ] Annotate both. Record the capture session for each image and the needle value for each dial.
- [ ] Split pad sessions into a tuning set and an untouched test set before looking at model results.

Keep these photos out of training except in explicit sim-to-real tests. Unknown capture sessions produce
a warning, not a failure. The evaluation protocol is tracked in
[#59](https://github.com/edra-unb-fga/dataset_generator_m1/issues/59).

The bounded [background performance round](../PERFORMANCE_ROUND_TWO.md) removes redundant work with
exact-output production evidence and unchanged defaults. Its [local report](../experiments/background-performance-v1/README.md)
does not complete #28. The [bounded rolling scheduler](../experiments/rolling-scheduler-v1/README.md) now removes batch barriers with exact-output evidence. Further gains require a scoped smoothing/fidelity or transport
decision; preserve deterministic commits, bounded memory, stop/resume and any explicit diversity policy.

## Later

- [ ] [#28](https://github.com/edra-unb-fga/dataset_generator_m1/issues/28): establish reviewed benchmark baselines by hardware class using continuous process-tree evidence. The [execution tuning workflow](../EXECUTION_TUNING.md) and [3–6 worker study](../experiments/execution-tuning-v1/README.md) provide one-host evidence. Broader baselines require additional hardware classes.
- [ ] [#31](https://github.com/edra-unb-fga/dataset_generator_m1/issues/31): implement reviewed typed nested placement without changing landing/manometro controls.
- [ ] Promote bounded decoded-asset caching only under measured representative reuse; synthesized-background caching remains experimental.
- [ ] Add COCO/RLE export only when real mask topology evidence justifies the additional format.
- [ ] Add family scaffolding and narrow hooks only after declarative rules prove insufficient.
- [ ] Evaluate random-phase synthesis for approved homogeneous microtextures.
- [ ] Evaluate patch quilting for structured textures after current mixer diversity is measured.

### Synthetic variation

The [synthetic-only study](../experiments/synthetic-variation-v1.md) sets the current direction: improve the
generator through general variation, using pads and dials as examples.

- [ ] Recover the pad misses added by distractors, once the new pad tuning set above exists.
- [x] Check planar box size against labels before attributing the Blender gap to realism. Loose planar
  labels caused it; see the study.
- [x] Measure planar boxes at half coverage instead of 3%. Retraining made the matched planar arm level with Blender.
- [ ] Apply lens distortion to part of a planar dataset, moving images and labels together.
- [ ] Compare model size with dataset size on a harder test set.
- [ ] Explore landmarks for symmetric patterns.

### Realism and real-image evidence

Round one delivered offline evaluation/reference foundations (#66), shared 2D illumination and wear (#67),
and procedural occlusion/final-mask acceptance (#68). See `REALISM_ROUND_ONE.md` and
`experiments/planar-surfaces-v1/README.md`. Broader real/physical acceptance below remains open; it does
not expand the historical #56 / PR #58 delivery. Preserve the retained material-lighting verdict and historical experiment evidence.

- [ ] [#59](https://github.com/edra-unb-fga/dataset_generator_m1/issues/59): evaluate external predictions on separate real and synthetic sets, with capture/session isolation, controlled training provenance, repeated seeds, uncertainty and failure slices.
- [ ] [#61](https://github.com/edra-unb-fga/dataset_generator_m1/issues/61): calibrate planar camera/physical scale and capture-effect severity from permitted real references; record unknowns and keep development references separate from final evaluation.
- [ ] [#62](https://github.com/edra-unb-fga/dataset_generator_m1/issues/62): extend the shipped qualitative shared field only with reference-supported physical/material evidence; retain the independent material prototype verdict and measured costs.
- [ ] [#63](https://github.com/edra-unb-fga/dataset_generator_m1/issues/63): study pad wear, surface interaction and environmental occlusion; distinguish appearance-only alpha invariants from deliberate visible-mask changes and coordinate with #31 only where relationships require it.
- [ ] [#64](https://github.com/edra-unb-fga/dataset_generator_m1/issues/64): compare planar synthesis and BlenderProc using matched scene/annotation contracts, real-image accuracy, equal dataset-size/time budgets and complete generation/setup costs.

Use #59's evaluation contract and keep real-reference requirements explicit; nominal engineering pilots can proceed before real captures. Use bounded paired pilots before
expensive studies; missing reference data or predictions must remain explicit evidence gaps. The separate optional [BlenderProc harness](../../experiments/blenderproc/README.md) now supports nominal
physical day/night engineering studies and canonical COCO/evaluator output. Its [pilot report](../experiments/blender-pilot-v1/README.md)
keeps calibration, model transfer, matched training budgets and richer environments open. Blender is
not a generator dependency or a core backend. Existing production defaults remain unchanged.

## Deferred

GUI, model training, GPU or distributed execution of the core planar generator, multi-family generation, exact quotas,
vendor-specific telemetry, and general legacy-config migration are deliberately outside the current
product boundary.

[External model-prediction evaluation/failure analysis (#59)](https://github.com/edra-unb-fga/dataset_generator_m1/issues/59) now has an offline scorer; real-data transfer and controlled external training remain future evidence, without a generator training dependency: preserve sample/manifests and configured versus measured conditions, compare real
evaluation separately from synthetic regression, and analyze scale, perspective, visibility, material
and camera slices without inferring training benefit from visual attractiveness.


The optional BlenderProc follow-up consolidates CPU/Colab GPU execution into saved, capability-selected
policies and verified portable input bundles. Native GPU OIDN removes the observed CPU-denoising
bottleneck. The separately recorded initialization study controls its renderer-session optimization;
see `experiments/blender-execution-v1/README.md`. This is engineering execution evidence, not completion
of #28/#64. The next planning session can concentrate on representative material/lighting/camera
conditions and eventual real-image/model evidence; major renderer/annotation redesign remains separate.


The [surface integration round](../REALISM_ROUND_THREE.md) adds shared deterministic RGB/data wear maps,
independent material/UV/light controls in the optional harness, and an opt-in shared 2D environmental
shade candidate. The [round report](../experiments/surface-integration-v1/README.md) records paired
coverage, native crops, measured costs and explicit negative/limited verdicts. Production defaults
remain unchanged. General caster recipes, calibrated material/camera response, richer scene geometry
and real detector evidence remain planning work under #62/#63/#64 and #59/#61. The isolated context
prototype branch is evidence for that discussion, not a promoted mesh-import backend. #28 remains a
multi-hardware performance requirement.


The [camera and environment round](../REALISM_ROUND_FOUR.md) introduces opt-in drone tilt/ground
controls, a prototype for explicitly configured rooms and outdoor walls, experimental linear-light
2D compositing and verified cell handoff. The [initial round evidence](../experiments/camera-environments-v1/README.md) is partial because host
swap-out guards stopped the local runs. The later [L4 completion report](../experiments/l4-camera-completion-v1/README.md)
records the completed camera cells, annotation checks, visual review and limited speed comparisons;
see [round four](../REALISM_ROUND_FOUR.md) for the full scope and limitations. The tested walls and
lighting remain visibly artificial, so environment geometry stays experimental and production defaults
remain unchanged. Real-image, model-transfer and multi-hardware requirements remain open.


The [round-five integration](../REALISM_ROUND_FIVE.md) adds conservative target-placement
contracts and an experimental local foreground-context treatment. Human-reviewed synthetic
studies remain engineering evidence; real calibration, independent evaluation, physically
grounded lighting and material work under #59, #61–#64 remain open.
