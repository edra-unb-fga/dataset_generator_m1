# Pi 5 detector candidates · 2026-12-13

**Start with independent, full-frame LiteRT INT8 at 256 for pads and 192 for bags.**
Use 0.40 pad and 0.50 bag confidence as development settings. At those cutoffs there
were 263/266 matched pad boxes with three extra predictions, including 19/21 matches
on small pads, and 27/27 matched bags with zero extras. The bag's median undirected
angle error was 1.94° and p95 was 5.77°. The median center error was 3.62% of the
axis-aligned width of the reference bag. A false bag alarm occurred on 2/28
bag-negative frames. Thresholds were selected on these samples.

Run [the kit](../../experiments/detectors/pi5/README.md) on the actual board before
selecting a runtime. Check the [50 ms gate](../proposals/pi5-dual-detector.md).
The x86 replay used 27 resized validation images encoded as a 10 fps MJPEG clip
to exercise scheduling and decoding. Both independent modes made 27 calls per model.
This fixture has no meaningful motion, thermal load or camera latency. The Pi, live
camera and application load remain unmeasured.

## Fixed confidence screen

Batch one, square letterbox, 0.25 confidence, IoU 0.70 suppression for raw exports.
Match predictions by descending score once per label at polygon IoU ≥ 0.50 in original
pixels. Small means horizontal extent under 15% of frame width. These are counts
at one threshold, separate from training mAP. Validation contains 180 real pad
images with 266 objects, all positive, and 27 real positive bag images. No new
test split was used to select these settings.

| Pad | Matches / 266 | Small / 21 | Extra boxes | Grass alarms / 20 |
| --- | ---: | ---: | ---: | ---: |
| NCNN FP32 192 | 258 | 15 | 7 | 0 |
| NCNN FP32 192 fine-tuned | 262 | 18 | 7 | 5 |
| NCNN FP32 224 | 263 | 19 | 6 | 5 |
| NCNN FP32 256 | 265 | 21 | 7 | 1 |
| NCNN FP32 320 | 265 | 21 | 8 | 0 |
| LiteRT INT8 192 | 258 | 15 | 5 | 0 |
| LiteRT INT8 256 | 265 | 21 | 6 | 0 |

The [192 fine-tune](../../experiments/detectors/edge/pad192.json) used batch 128,
AdamW and patience 8. Best epoch 8, stopped at 16. It recovered three small targets
in aggregate but median matched IoU fell from 0.964 to 0.957. Keep it experimental.
The grass probe is correlated and contains display overlays. The real pad validation
filter excludes very small and poorly clipped examples. Collect clean empty scenes,
distant pads and paired pad/OBB labels from new recordings before a deployment decision.

| Bag | Matches / 27 | Extra boxes | Median IoU | Median angle error | Negative alarms / 28 |
| --- | ---: | ---: | ---: | ---: | ---: |
| NCNN FP32 192 | 27 | 2 | 0.863 | 1.59° | 6 |
| NCNN FP32 256 | 27 | 0 | 0.893 | 1.43° | 6 |
| NCNN FP32 320 | 27 | 1 | 0.890 | 0.88° | 5 |
| LiteRT INT8 192 | 27 | 1 | 0.854 | 1.94° | 5 |
| LiteRT INT8 256 | 27 | 0 | 0.884 | 1.32° | 9 |

The 192 INT8 cascade required a unique pad. Only 24/27 positive frames yielded a
crop containing the reference bag. At 10%, 20% and 35% padding per side it matched
24, 24 and 23 bags respectively. Without paired pad labels we cannot determine
whether the selected pad was correct. Keep full-frame inference as the first choice.
INT8 retained the match counts, so defer QAT and further formats until Pi timing.

**Off-pad failure.** The earlier field preprocessing masked an inset only for positives.
With identical masking both classes still have different recording contexts. No full-frame
model in this screen located any of 16 tabletop centers within 5% of image width at 0.25.
The 28 negative frames include camera graphics and mostly pad scenes. These probes
cannot estimate operational false alarms per minute. Add real off-pad footage if
that setting matters. Collect hard negatives with the same camera even for pad-only use.

## Evidence and audit

Follow [the run instructions](../../experiments/detectors/README.md). Private evidence
lives under outputs/experiments/pi5-v1, including scores.json with per-image misses,
thresholds.json, grass.json, results/, tune/, models/, pi5-kit.zip and preserved/.
The L4 balance changed from 191.06 to 190.64 CU during the session. CPU export used
the same VM. LiteRT required NCHW handling and a CPU-only JAX backend. Verify
the deployed operator precision on ARM. INT8 tensors alone do not guarantee every
operator runs in integer arithmetic.

- Pad snapshot 758bd2fc49e35d9835cefd563f2dea63ca9d3446b51a7496d5aacacc6c98d3f6
- Bag snapshot 16bcc34be4bbce17bd8d29058d6b7c7d6d3d6c04328d5d09abbb06c472ed18f6
- Fine-tuned checkpoint 4a25d79e26563704f9c15746cfbbd2f845b031d82d885947497880fc0a84a617
- Each task calibrated on 512 real and 640 synthetic training samples.
  The pad mix includes 320 Blender and 320 planar images. See the
  [checkpoint inventory](../proposals/pi5-dual-detector.md) for original model hashes.

The [workflow audit](../proposals/vision-workflow.md) led to four regression
checks. Nonempty pools need run.json for recovery. Only compatible prepared
generation may reuse preflight. CLI QA uses resolved overrides. Unbound detection
exports must use visible semantics. The optional bag renderer was ported onto
the current Blender planning path. A guarded 256 px CPU smoke test accepted
one clean bag (343 visible pixels) and one bare negative. The positive yielded
an oriented label and the negative an empty label. A swap warning occurred.
This verifies the integration on two scenes. A complete new batch and comparison
of transfer across generation approaches remain open.
