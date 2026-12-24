# Dataset Generator M1 Domain Context

This file defines the project language. It intentionally describes the domain, not the implementation.

- **Family**: one coherent annotation problem with an ordered class catalog, asset-mapping rules, and geometric policies. It is either built in or a YAML file supplied by the user. A run has exactly one family. Changing a family's class catalog starts a new generation contract rather than resuming or silently merging incompatible historical pools.
- **Scene preset**: a reusable description of an environment and its visual conditions, independently of the target annotation family.
- **Scene mixture**: weighted choices of scene presets used to vary the environmental context across samples.
- **Composer**: the strict, versioned user configuration that selects subject profiles plus typed inline values and optional ordered appearance effects.
- **Profile bundle**: reusable executable YAML plus machine metadata and human documentation for one typed subject.
- **Resolved generation contract**: the immutable, hashed runtime input produced from a composer, referenced profiles, declared overrides, family definition, and recipes.
- **Asset catalog**: the validated, fingerprinted inventory of decodable source images, mappings, groups, metadata, and sampling weights available to a run.
- **Background recipe**: a versioned, typed, acyclic graph that combines one or more catalog backgrounds into one RGB scene canvas.
- **Background mixing profile**: versioned sampling weights over available background recipes; it changes selection frequency, not recipe algorithms.
- **Scene plan**: deterministic sampled intent for a slot and candidate attempt: asset choices, normalized random draws, placements, camera window, recipe, and one global homography.
- **Candidate**: one attempt to realize a slot. It either becomes an accepted sample or produces a typed rejection record.
- **Sample**: an accepted rendered image with annotations, geometry evidence, source lineage, timings, and QA evidence.
- **Annotation evidence**: durable per-instance projected alpha coverage. Full coverage is the clipped
  silhouette before later-object occlusion; visible coverage is the final attributable contribution.
- **Generation pool**: a resumable, auditable collection of compatible samples and rejections. It is not yet a train/validation/test dataset.
- **Run control record**: the atomic desired/actual coordinator state paired with an append-only event log for pause, continue, stop, completion, and resume.
- **Variation**: the measured spread of named factors across a dataset, such as light, wear, tilt or background.
- **Realism**: physically based light and geometry. It does not mean that an image looks convincing.
- **Variant**: a named, schema-validated overlay used to compare experimental scene or appearance settings while preserving shared choices and random quantiles.
- **Appearance treatment**: one ordered background/foreground/final effect configuration in a paired study. It may change pixels but not assets, geometry, masks, annotations, recipes, or output dimensions.
- **Effect trace**: the stable transform ID, independent seed, activation, sampled parameters, pixel count, and exclusive call duration recorded by the production renderer.
- **Modeled production-equivalent cost**: shared synthesis plus rendering, encoding, and writing assigned to one treatment so experimental cost can be compared with normal sample work.
- **Exported dataset**: one or more compatible pools remapped and split into a training format such as YOLO.
- **Content-disjoint identity**: the source-content hash used to prevent byte-identical foreground or background assets from crossing a strict asset-disjoint split; logical paths remain provenance only.
- **Accepted-output ETA**: an environment-local completion range based on accepted throughput and rejection behavior, rather than candidate rendering cost alone.
- **Observation record**: a sanitized local performance record keyed by cost-relevant contract inputs and environment class; it never includes private paths, usernames, or hostnames.
- **Diagnostic completeness**: preservation of bounded object-attempt evidence for every rejected candidate, including candidates with zero accepted objects.

## Invariants

1. Foreground and background inhabit one coplanar scene and use the same scene-to-output homography.
2. Detection boxes are derived from final transformed visible instance coverage at the family threshold.
3. A foreground maps to exactly one declared class; class order is explicit and stable.
4. Random streams are derived from `(run_seed, slot, candidate_attempt, stream_name)`; the empty/non-empty draw is fixed per slot. Appearance, telemetry, display mode, and worker count cannot alter scene plans or annotations.
5. Exact Albumentations pixels are not a reproducibility promise. Scene identity, geometry, annotations, lineage, and ordered records are.
6. Empty samples are intentional negatives. Accidental all-rejected candidates do not silently become negatives.
7. Workers render candidates and return compact results. Only the coordinator writes pool state or terminal output.
8. Each appearance effect owns a stream derived from its stable ID and stage. Adding an earlier effect cannot perturb later effect parameters, affine geometry, or annotations.
