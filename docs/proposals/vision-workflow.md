# From generated samples to a tested detector

Discussion draft · 2026-12-13 · No change to shipped commands or defaults

**Make the next Pi comparison reproducible first.** Give training and deployment experiments
an independently installable Python package in this repository. Keep pad and Lipobag recipes
beside the studies that own them. Delay a separate repository until a second project can use the
package without importing generator internals. Use the [Pi 5 plan](pi5-dual-detector.md) as the
first acceptance exercise.

## Why now

Pad detection and Lipobag oriented detection both needed dataset assembly, recording-aware splits,
checkpoint selection, remote runs, prediction capture, threshold sweeps and review. Those repeated
jobs are good candidates for reuse. The definition of a correct pad crop, a visible bag, a valid
negative and a useful angle still varies by task. Keep these choices visible in recipes and tests.

### Evidence from this checkout

Reviewed local main at `93e91d4`, GitHub main at `0b9eda5` (PR #89), the detached Lipobag
study, local run artifacts and [Project 13](https://github.com/orgs/edra-unb-fga/projects/13).
This is a targeted inspection, not a full correctness or performance audit.

| Observation | Concrete consequence | First action |
| --- | --- | --- |
| The Lipobag worktree has uncommitted and untracked code based on the earlier revision. PR #89 changes the same Blender planning path, including material and mixture handling. | Copying the old files over current main could discard new behavior. A Git SHA alone cannot reproduce the experiments. | Preserve the exact overlay and recipes with hashes. Port selected changes onto current main in a separate worktree and compare frozen jobs, including runs without a bag. |
| Pad training and Lipobag v2/v3 scripts currently live under ignored outputs. Some scripts depend on Colab paths, fixed counts, filenames and prior stages. | A clean clone cannot replay them. Cleanup could delete the only implementation. | Preserve a private read-only inventory first. Track sanitized study definitions and the smallest replay fixture for each task. |
| The [existing evaluator](../EVALUATION.md) already binds datasets to predictions, checks image coverage, and scores COCO boxes and masks. | Rebuilding it inside the trainer would duplicate a useful interface. Rotated boxes still require explicit semantics. | Start with its external bbox prediction format. Add an explicit OBB reader and scorer with versioned fixtures. |
| The retained [#84 prototype](https://github.com/edra-unb-fga/dataset_generator_m1/tree/c4024550a81cf253b592015c755f751cb222656c/prototypes/cross_engine_contract) distinguishes planar alpha from binary Blender masks. Its fixtures are illustrative. | A single raster conversion would silently lose evidence. | Exercise one real native record of each kind plus an intentional negative and a rejection. Preserve references to original evidence. |
| On GitHub main, study directories contain 15 files named `remote.py` and 12 named `supervisor.py`. | There is a useful audit target here. Matching filenames alone do not prove matching behavior. | Compare two actual controllers for setup, retry, hashes, timeout, recovery and release before extracting shared behavior. |

## Proposed ownership

| Location | Owns | Keeps out |
| --- | --- | --- |
| `src/dataset_generator_m1/` | Planar contracts, generation, inspection, split/export and current offline evaluator | Torch, Ultralytics, Colab credentials and Pi runtime dependencies |
| `experiments/blenderproc/` and existing Blender modules | Asset baking, native scene plans, guarded execution and evidence | General training loops and deployment scheduling |
| `packages/vision_runs/` (proposed) | A separate pyproject, lock, CLI, tests, run records, Ultralytics adapter and export verification | Generator imports, pad-specific filters and private paths |
| `experiments/detectors/{pad,lipobag,pi5}/` (proposed) | Study recipes, adapters from native inputs, task-specific checks, hardware harness and tiny public fixtures | Weights, raw captures, credentials and environment installs |
| [Study index](../experiments/README.md) and ignored outputs | Tracked decisions and relative evidence links, private large artifacts located by digest | Reliance on this workstation's directory layout |

Keep independent environments at first. The generator supports Python 3.13+ and already has
schema and packaging checks. The Pi image and export tools may need different Python versions
and native wheels. A single shared dependency lock would couple their upgrades. The Pi runner
should be able to load an exported artifact without the trainer or Blender installed.

**Repository decision.** Start with ordinary directories and one atomic review for a producer
and consumer change. A Git submodule adds a second commit, pointer update, recursive checkout
and CI coordination before we know the interface is stable. Extract when a separate consumer
can train, export and replay predictions from files alone and needs an independent release.
Then prefer a versioned wheel or pinned Git dependency. Reserve a submodule for a genuine need
to check out the exact editable source of both projects together.

## The minimum interface to implement

Treat the following as proposed records. Keep the existing pool, study and evaluation schemas
readable. A record can point to a verified artifact without copying the data.

1. **Dataset snapshot.** Ordered class map, task, image dimensions, annotation representation,
   full/visible/unknown semantics, stable sample IDs, source digest, recording or augmentation
   family, split assignment and role. Store split membership separately from sampling weights.
   An intentionally empty label, a failed sample and an unreviewed frame are three distinct states.
   Fail on conflicting class maps, duplicate content or recording overlap across protected splits.
2. **Run specification and receipt.** Hash the resolved recipe, snapshot, initial weights,
   source revision plus dirty patch and untracked source hashes, adapter versions, seed and
   dependency lock. Record the actual command, effective arguments, selected epoch and reason,
   device, timing, costs and artifact hashes. Keep attempts under unique IDs. Preserve failure
   logs and partial status. Resume only verified compatible stages. Never mark a run complete
   solely because a ZIP or checkpoint exists.
3. **Export record.** Parent checkpoint, exact format, precision, shape, preprocessing, calibration
   selection and digest, tool and runtime versions, output layout, coordinate convention,
   end-to-end or raw head, suppression settings and parity results. A failed or unsupported
   conversion is an outcome. Prevent silent fallback to another precision.
4. **Predictions and measurements.** Reuse evaluation dataset hashes and explicit processed IDs.
   Include empty predictions. For OBB retain four image-space corners and specify units, ordering
   and undirected angle convention. Preserve original frame ID, capture timestamp, crop, scale,
   padding and inverse transform. Record score threshold, overlap method, denominators and
   per-frame timing. Keep COCO AP, Ultralytics OBB AP, polygon IoU and center-only checks distinct.

First exercise these with a local replay of archived predictions. One command should answer
“Which model produced this box, from which data, under which image transform?” A second should
compare two exports and reject mismatched sample sets. Add a training command using the same
records after replay works. Use a subprocess for the optional Colab runner with explicit upload,
download verification, timeout, cancellation and release. Keep the first implementation file-based.

## Core audit and improvement backlog

Start by tracing a pad from public CLI through export and a bag from Blender job through OBB.
For each trace record the owning module, validated input, output, failure behavior and one
test through the caller's interface. Prioritize by failures and cost of change, not line count.

| Audit target on GitHub main | What to verify | Acceptance evidence |
| --- | --- | --- |
| `cli.py`, `guided_start.py`, `config.py`, `preparation.py` | Compare CLI, guided and programmatic resolution. Check path handling, overrides, schema drift and errors. | Same resolved hash for equivalent inputs, identical typed failures and one machine-readable CLI error. |
| `scene.py` planning and rendering, `annotation_evidence.py` | Trace placement, mask ownership and box derivation. Keep planar foreground and background on the same homography and preserve alpha through appearance effects. | Golden fixtures for clipping, overlap, empty and rejected attempts. Appearance changes leave geometry and masks identical. Verify native Blender masks independently. |
| `generator.py::_generate_owned_pool`, `runstore.py`, `ownership.py` | Separate ordered commits from scheduling and display where they change independently. Audit interrupted writes and stale ownership. | Kill and resume in a fixture. Compare accepted IDs, rejection lineage and hashes across worker counts. Reject incompatible resume. |
| `blender_pilot.py::prepare`, isolated renderer and exporter | Trace config resolution, sampling, sealing, resource guards and accepted-output verification. Check for overrides applied after validation. | Fixture for no-bag compatibility, scene-mixture behavior and OBB export. Explicitly record planned versus achieved camera and retries. |
| `exporter.py`, `evaluation_io.py`, `evaluation.py` | Follow class maps, group splits, evidence semantics and prediction coverage through real consumers. | Reject invalid corners, unknown classes, partial coverage and leakage. Test angle wrap and non-square image transforms. |
| Humans and agents | Have a fresh reader locate a shipped default, rerun a tiny study, explain a failed slot and find a checkpoint's provenance. | One task-oriented map linked from README and AGENTS, short local instructions at genuine environment changes, executable examples, link and schema checks. |

Keep characterized behavior behind the existing interface as each module changes. Preserve a
historical run's identity or document an explicit version change. Avoid a broad file move, a common
renderer superclass, a second metric dashboard or a generic distributed scheduler in this pass.

## Study triage and sequence

| Study family | Action |
| --- | --- |
| Pad smoke and subsequent mixed run | Preserve both model identities, record why the later run superseded the smoke run, extract the split audit and detector recipe. |
| Lipobag asset studies, v2 and v3 | Preserve offline bake recipes, native OBB checks, matched layouts, failed visibility trials, checkpoints and off-pad failures. Keep scenario weights experimental. |
| Colab scripts and postprocessing | Capture working versions and known failure fixes. Extract the shared launcher and result reader only after comparing two replays. |
| Historical rendering and performance work | Reuse the existing study index and [retention policy](../EXPERIMENT_RETENTION.md). Mark current, experimental, superseded or unique local evidence. Keep raw assets private. |

1. **Before the next GPU job** (roughly half to one engineering day). Inventory the active
   outputs and worktrees, preserve dirty sources, create one receipt per baseline, and run a
   no-GPU replay for one pad and one bag fixture including negatives. Stop expanding the tracking
   work once these can be traced and compared. If hardware is available, take a baseline timing
   trace in parallel.
2. **First vertical slice** (roughly one to two days). Run the [Pi study](pi5-dual-detector.md)
   through the proposed package. Start with the two existing checkpoints and two export formats.
   Verify in a clean checkout that the generator still installs and tests without trainer extras.
3. **After a measured bottleneck or failure**. Add only the necessary fine-tuning, quantization
   or scheduling work. Refactor one generator module per characterized behavior change. Rerun the
   same fixture and record the decision before starting another.

These estimates concern engineering work, exclude hardware access and training, and are not
prerequisites for collecting urgent footage. No deletion, migration or public posting is proposed
as part of the initial replay.

## Project alignment

Use [#91](https://github.com/edra-unb-fga/dataset_generator_m1/issues/91) for navigation and evidence,
[#84](https://github.com/edra-unb-fga/dataset_generator_m1/issues/84) for interchange,
[#59](https://github.com/edra-unb-fga/dataset_generator_m1/issues/59) for external predictions and failure
analysis, and [#90](https://github.com/edra-unb-fga/dataset_generator_m1/issues/90) for distinguishing
safety stops from benchmark validity. Keep strict benchmark rules explicit. Model optimization
does not settle [#64](https://github.com/edra-unb-fga/dataset_generator_m1/issues/64), which needs
matched real-transfer and cost comparisons across generation methods. Reconcile any new issue
with existing scope after the proposal is decided.
