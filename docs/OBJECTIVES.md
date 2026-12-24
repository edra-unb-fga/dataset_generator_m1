# Objectives

This page states what the project is for, what it tries to show and how results are judged. The
[roadmap](ROADMAP.md) orders the work, GitHub issues hold its status, and the [specification](SPEC.md)
describes what the code does today. If a study or feature conflicts with this page, change one of them
on purpose.

## Purpose

Turn target designs and backgrounds into labelled detector datasets that others can reproduce and
inspect. Every image should show how its objects, labels and effects came about.

The generator is the product. Drone missions such as landing pads, manometer dials and Lipobags are
test cases: they show where the tool fails, but they do not define its limits.

## What it should support

| Input | Engine | State |
|---|---|---|
| Flat designs: pads, dials, signs, markers, panels | 2D planar renderer, always installed | Works for three built-in families. Users cannot yet add one without editing the package. |
| 3D objects | Blender, as an optional second engine | Works through separate experimental scripts. It is not yet part of the command-line tool. |

Both engines should share one command-line tool, dataset format, set of label rules and set of checks.
People who only use flat designs should never need Blender.

Designs stay fixed, because a real pad or dial has one correct drawing. Variety comes from foreground
effects, scenes, viewpoints and plausible distractors.

## Research question

> For flat objects, when does physically based rendering still beat 2D compositing once label rules and
> budgets match?

Earlier published work gives mixed answers about variation and realism. Three hypotheses follow, and each one can fail:

| Hypothesis | It fails if |
|---|---|
| **Variation:** with the same number of images and training steps, widening scene and foreground variation helps more than switching from 2D to Blender. | Switching engine helps at least as much, or variation makes no meaningful difference. |
| **Cost:** 2D reaches the same result for less compute and less human setup time. | Blender reaches it for the same or lower total cost. |
| **Smaller models:** more synthetic images let a small detector catch up with a larger one. | Extra images do not narrow the gap. |

*Variation* means the measured spread of named factors, such as light, wear, tilt or background.
*Realism* means physically based light and geometry. Looking realistic to a reviewer is neither.

### What we know now

- On one narrow set of real pad photos, 2D and Blender score about the same with corrected labels. An
  earlier Blender lead came from how box edges were measured. See the
  [variation study](experiments/synthetic-variation-v1.md).
- That photo set shaped the design, so it cannot confirm any hypothesis.
- Foreground variation reduced missed pads on real photos and reading errors on synthetic dials.
- Cost has not been compared fairly. The smaller-model hypothesis is untested.

## How results are judged

Start with these measures. New evidence may add measures or change their weight. Record the change and
its reason here before using it to pick a winner.

1. **Missed objects at an equal false-alarm rate.** Count false alarms on real scenes without the target.
   Match each prediction to one object and require the right class.
2. **Class mix-ups and box accuracy** (mAP50–95), reported beside it.
3. **Cost:** compute, rejected images and human setup time.

A comparison that supports a claim must:

- write down its decision rule and smallest meaningful difference before scoring;
- match label rules, source material, image counts and training steps, or state what differs;
- use at least three training seeds and report uncertainty by recording session, not by image;
- keep results from synthetic and real test images separate.

## Data rules

| Data | Training | Choosing settings | Final test |
|---|---|---|---|
| Synthetic images | Yes | Yes | No |
| Existing real pad photos | Reference models and mission detectors only | Yes | No, they already influenced the design |
| Final test photos | Never | Never | Yes, once per declared study |

- Evidence for the generator comes from models trained only on synthetic images. A model trained on real
  photos may appear beside them as a labelled reference.
- Mission detectors may train on whatever works best. Their results do not count as evidence for the
  generator.
- The final test will combine new recording sessions with a public dataset. Split by whole session, and
  lock the test before any model sees it.
- An unknown recording session produces a warning, not a failure.

## Not goals

- Proving that realism never matters, or that 2D suits every object.
- Requiring Blender for ordinary use.
- Predicting real performance from how good synthetic images look.
- A graphical interface, or a general 3D simulator with physics.
