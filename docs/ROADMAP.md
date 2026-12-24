# Roadmap

This page gives the order of work and the reasons for it. **Issues hold status, scope and finish lines.**
The [project board](https://github.com/orgs/edra-unb-fga/projects/13) shows priority and progress. See
[objectives](OBJECTIVES.md) for the goals behind this order. There are no fixed dates.

## Now: a sound base

These come first because later studies and features depend on correct geometry and a usable tool.

| Order | Work | Why |
|---|---|---|
| 1 | [#109](https://github.com/edra-unb-fga/dataset_generator_m1/issues/109) Keep object size constant when it rotates | A pad turned 45° shrinks to about 71% of its size. Distortion, landmarks and studies build on this geometry. |
| 2 | [#110](https://github.com/edra-unb-fga/dataset_generator_m1/issues/110) Correct outline labels | Segmentation outlines are too small, and very thin objects can stop a run. |
| 3 | [#112](https://github.com/edra-unb-fga/dataset_generator_m1/issues/112) Reliable first dataset and resume | A new user can get an empty split, and a resumed run can miss lost images. |
| 4 | [#111](https://github.com/edra-unb-fga/dataset_generator_m1/issues/111) Let users add their own objects | The generator cannot be a general tool while new objects need package edits. |
| 5 | [#116](https://github.com/edra-unb-fga/dataset_generator_m1/issues/116) Release under Apache-2.0 | Others have no clear permission to use the public code. |

**In parallel, when photos are available:** [#96](https://github.com/edra-unb-fga/dataset_generator_m1/issues/96) builds the final real test. It needs new pad sessions, empty
scenes and 20–50 annotated dial photos. A public landing-pad dataset can be prepared first.

## Next: evidence and reach

| Work | Needs first |
|---|---|
| [#113](https://github.com/edra-unb-fga/dataset_generator_m1/issues/113) Lens distortion on part of a 2D dataset | [#109](https://github.com/edra-unb-fga/dataset_generator_m1/issues/109) |
| [#84](https://github.com/edra-unb-fga/dataset_generator_m1/issues/84) Blender as an optional second engine | [#109](https://github.com/edra-unb-fga/dataset_generator_m1/issues/109), [#110](https://github.com/edra-unb-fga/dataset_generator_m1/issues/110) |
| [#98](https://github.com/edra-unb-fga/dataset_generator_m1/issues/98) Fair 2D and Blender comparison: the main study | [#84](https://github.com/edra-unb-fga/dataset_generator_m1/issues/84), [#96](https://github.com/edra-unb-fga/dataset_generator_m1/issues/96) |
| [#115](https://github.com/edra-unb-fga/dataset_generator_m1/issues/115) Recover pad misses added by distractors | New tuning recordings from [#96](https://github.com/edra-unb-fga/dataset_generator_m1/issues/96) |
| [#114](https://github.com/edra-unb-fga/dataset_generator_m1/issues/114) Model size against dataset size | [#96](https://github.com/edra-unb-fga/dataset_generator_m1/issues/96) |
| [#91](https://github.com/edra-unb-fga/dataset_generator_m1/issues/91) Store large results outside this computer | Test of Colab saving to Google Drive |

## Later

| Work | Start when |
|---|---|
| [#95](https://github.com/edra-unb-fga/dataset_generator_m1/issues/95) Pad and bag detection on Raspberry Pi 5 | A board is available, or a mission date is set |
| [#29](https://github.com/edra-unb-fga/dataset_generator_m1/issues/29) Meet the requested object count more often | A dataset needs dense scenes; review after [#109](https://github.com/edra-unb-fga/dataset_generator_m1/issues/109) |
| [#87](https://github.com/edra-unb-fga/dataset_generator_m1/issues/87) Better 3D lighting | Blender works as a second engine |
| [#61](https://github.com/edra-unb-fga/dataset_generator_m1/issues/61) Match real camera, light and wear | Measured reference photos exist |
| [#27](https://github.com/edra-unb-fga/dataset_generator_m1/issues/27) Background quality warnings | Labelled good and bad examples exist |
| [#90](https://github.com/edra-unb-fga/dataset_generator_m1/issues/90) Clearer memory and resource limits | Limits stop a valid run, or fail to stop a bad one |
| [#28](https://github.com/edra-unb-fga/dataset_generator_m1/issues/28) Benchmarks across computers | A second kind of computer is available |
| Landmarks for pads and dials (no issue yet) | Object size is fixed and a mission needs position or angle |
| [#31](https://github.com/edra-unb-fga/dataset_generator_m1/issues/31) Objects inside other objects | A real design needs it |

## Not planned

- Blender as a required dependency, or a graphical interface.
- Exact object quotas for every image.
- More visual-realism rounds without a measured failure to fix.
- Performance tuning based on a single computer.
- COCO/RLE export, Python plugins or other new formats without a user who needs them.
- Full 6DoF pose. It needs a camera model first; landmarks come before it.

## Earlier work

The [2026 roadmap](archive/ROADMAP_2026.md) and [workflow delivery record](archive/PRACTICAL_WORKFLOW.md)
keep the history of finished rounds. They no longer describe current priorities. The
[study index](experiments/README.md) lists results.
