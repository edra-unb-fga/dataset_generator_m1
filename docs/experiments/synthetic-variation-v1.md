# Synthetic-only variation study v1

Can training on synthetic images alone detect the real objects, and which kinds of variation help?
Run on 22–23 December 2026. Raw pools, weights and predictions stay outside Git.

## Setup

Every arm started from the generic `yolo26n.pt` and trained for about 3,000 steps with Ultralytics
8.4.234: 320 px, batch 64, AdamW, initial rate 0.0015, cosine decay, mosaic 0.15, scale 0.2 and
translation 0.05. Each arm has three seeds, and the final weights were scored without checkpoint
selection. Most runs used an L4 GPU. The later ones used a T4, including all distractor arms and the
last dial seeds.

Arms with the same tilt setting share seed, geometry and backgrounds, so they differ only in the named
treatment. Stronger tilt changes which candidates are accepted, so those scenes differ.

The pad test set is 1,235 Roboflow photos with 1,555 labelled pads, none used in training. It is narrow:
sampled photos show two floors and clean prints, and 811 are augmented copies. The 102 desk frames were
judged by eye to contain no pad. They are cluttered indoor scenes, unlike the intended use, so read them
as a side check.

## Pads

Values are three-seed means at confidence 0.50, matched at IoU 0.50 regardless of class. The empty-scene
column uses 314 synthetic scenes with distractors and no pad, on held-out backgrounds. A dash means not
measured.

| Training images | mAP50–95, photos | Missed, all photos | Missed, unaugmented | Desk alarms /102 by seed | Empty-scene alarms |
|---|---:|---:|---:|---:|---:|
| 993 Blender | 90.2 | 1.8% | 0.9% | 49, 62, 65 | – |
| 993 planar | 86.7 | – | – | 66, 70, 52 | – |
| 3,195 planar | 87.3 | 2.1% | 0.7% | 45, 61, 57 | 78–81% |
| 7,196 planar | 86.9 | – | – | 45, 40, 61 | – |
| 3,195, foreground variation | 86.4 | 1.5% | 0.5% | 58, 44, 36 | 82–86% |
| 3,215, more tilt | 87.5 | – | – | 51, 63, 51 | – |
| 3,215, both | 86.7 | – | – | 43, 59, 60 | – |
| 3,195, distractors | 82.4 | 16.0% | 6.6% | 4, 0, 3 | 0.3–1.0% |
| 3,195, distractors and foreground variation | 85.3 | 7.3% | 3.7% | 5, 6, 8 | 0.3% |
| 3,215, distractors, foreground variation and tilt | 85.2 | 7.4% | 3.6% | 9, 4, 16 | 0–1.3% |

- Seven times more planar images gave no clear gain on this easy test.
- Without distractors, models treat most flat coloured objects as pads.
- Distractors remove nearly all of those alarms but make the model stricter. Many inspected misses were
  prints with shifted blue, blur, steep tilt, clipping or augmentation damage.
- Foreground variation recovers over half of the added misses. Extra tilt adds nothing clear on top.
- The empty-scene test uses the same object kinds as training. It does not show how the model handles
  unfamiliar objects.
- Blender's lead on box accuracy came from how planar boxes were measured. See below.

### Box size

Planar labels used to include every pixel above alpha 8 of 255, about 3% coverage. Blender labels come from sharp
masks. Measured at half coverage, planar pad boxes are about 0.6 px tighter per side, or 1% smaller
at the median. The trained models learned that difference: on the same Blender images, planar models draw
boxes about 1% larger than the labels.

Three arms were retrained on the same images with labels re-measured at half coverage, using three seeds
and the same number of training steps. Only the label edges changed.

| Training images | mAP50–95, 3% labels | mAP50–95, half coverage | Missed, before and after | Desk alarms by seed, before | After |
|---|---:|---:|---|---|---|
| 993 Blender | 90.2 (unchanged labels) | – | 1.8% | 49, 62, 65 | – |
| 993 planar | 86.7 | **90.9** | 2.0%, 1.9% | 66, 70, 52 | 66, 54, 55 |
| 3.2k planar, foreground variation and tilt | 86.7 | **90.6** | 1.4%, 1.5% | 43, 59, 60 | 59, 56, 56 |
| 3.2k planar, distractors and foreground variation | 85.3 | **88.6** | 7.3%, 8.3% | 5, 6, 8 | 17, 4, 5 |

- With matched image counts, the planar arm is now level with Blender. Its seeds span 90.5–91.2 and
  Blender's 89.7–90.6. The earlier gap came from label measurement, so it is not evidence for realism.
- Detection changed little. The distractor arm missed slightly more pads, and one of its seeds raised more
  desk alarms. The older distractor models trained on a T4 and the new ones on an L4.
- All models still draw boxes 1–2% larger than the hand labels. After removing each model's remaining
  offset, chosen on other photos, Blender scores 92.8, matched planar 91.7 and the varied planar arm 93.8.
  This check uses a separate scorer on saved predictions.
- The photo set is narrow and informed the design. Level scores here do not show equal results elsewhere.

Built-in families now use half coverage. Other tables in this report use the older labels.

### Share of empty images

These pools asked for 12.5% empty images and got 14.5–18.6%, because rejected candidates redrew the
choice. Arms with the same geometry had the same share, so those comparisons hold; tilt arms had about
one point more empty images. Generation now fixes the choice per slot. Reproduce these pools with commit
`28f1e36`.

## Manometers

No real dial photos were available. The stress set has 600 synthetic images on held-out backgrounds, with
shade, fog, blur and compression that no arm trained on. Every arm found at least 99.7% of the dials;
the errors were in the reading band.

| Treatment | Trainer flips | Wrong band, over 2 units from an edge | Within 2 units |
|---|---|---:|---:|
| `realistic-heavy` | off | 13.1% | 39.7% |
| Foreground variation | off | 8.1% | 29.2% |
| More tilt | off | 10.2% | 34.3% |
| Both | off | 8.2% | 28.9% |
| `realistic-heavy` | left-right 0.5 | 36.4% | 51.7% |
| Both | left-right 0.5 | 30.8% | 48.9% |

Ultralytics flips half of the training images left-right by default and keeps the label. A mirrored dial
shows another reading. With flips on, about half of the errors were the exact mirror band. Turn flips off
for dials.

## Decisions

- New manometro composers use `foreground-varied`.
- `scene.distractors` stays opt-in. `landing-pad_distractors.yaml` pairs it with foreground variation.
- Training warns about flips unless the recipe sets `mirror_safe`.

## Open

Pad misses are still above the arm without distractors. Next checks are colour ranges matched to real
prints, clipped pads, a lower distractor probability and distractors that receive foreground effects.
Choose those settings on other data, because this photo set has now informed the design.
