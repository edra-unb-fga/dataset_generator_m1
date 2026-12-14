# Raspberry Pi 5 study for pad detection and Lipobag orientation

Proposal · 2026-12-13 · CPU-only, 64-bit Raspberry Pi OS assumed

**Decision to make.** Can one camera feed supply a fresh pad box and a fresh oriented
bag box every 50 ms on the intended Pi, with usable position and angle accuracy?
If that fails, measure the cost of allowing an older pad estimate. Keep those claims separate.
The current workstation is x86-64. No Pi timing, conversion or low-resolution accuracy is
claimed here. This is the first intended study for the [workflow proposal](vision-workflow.md).

## Freeze these baselines

Local paths are relative to the project root and ignored by Git. Verify SHA-256 before use.

| Artifact | SHA-256 |
| --- | --- |
| `outputs/pad-next/results/best.pt` | `99c961924f0fda879b22032673062c37d540761bc882e4a67161fe3e5c75b5de` |
| `outputs/experiments/lipobag-v3/lipobag-nano320.pt` | `819bd13375b39dd58c71bb95f4eb212a3941459b50de3b8726582acfd7ee0913` |
| `outputs/experiments/lipobag-v3/lipobag-small448.pt` | `292cd51e8eb750086449ba8b9b09760b14b6e1f98d405992d985cc28d36e78a0` |

The pad model is YOLO26n trained at 320 px for 96 epochs. Its real validation mAP50–95
was 0.979 on 180 images, with no negative images in that split. The bag nano at 320
scored 0.769 on 29 positive real frames from two held-out recordings. The small model at
448 is a quality reference. The previous tabletop check exposed strong context dependence.
None of these measurements establishes that the pair works on a live feed.

## Stage 1 · Find the smallest useful pad input

1. Reuse the pad checkpoint at 320, 256, 224, 192 and 160. Start with 320 and 192.
   Use batch one, the actual camera aspect ratio, and the same resize, padding and coordinate
   inversion as deployment. Test stride-aligned rectangular inputs only if the backend and
   camera crop agree. Preserve the original camera frame for the bag crop.
2. Use the 180 real validation images for development. Inspect the existing review exports
   for confirmed boxes and intentional negatives. Keep recordings together, exclude drafts
   and embedded detector overlays from ground truth, flag closeups separately, and include
   small pads, edges, more than one pad, empty scenes, glare, shadows and oblique views.
3. Record precision, recall, box IoU and center error divided by pad width, by size and
   clipping. Count wrong-pad selections, false locks and runs of consecutive misses on video.
   Prefer the smallest input within one percentage point of reference recall as a provisional
   screen. Always show counts and paired failures. On a small slice review every lost case.
4. For bag-positive frames with verified pad and bag annotations, measure whether the chosen
   predicted crop contains all four reference bag corners, as well as the fraction of the bag
   retained. Include missed pads in the denominator. The separate pad and bag benchmarks
   cannot answer this question. Manually review pad boxes on existing bag images if no paired
   labels exist. Reserve complete new recordings for a later independent check.

## Stage 2 · Test the pair before training

Run the existing bag nano at 320, 288, 256, 224, 192 and 160. Use 384 only as an optional
reference. Report full-frame and crop results separately. Start with a 192 pad and 192 bag,
then increase the input of whichever stage causes the failures. Do a quick timing screen
of each stage alone first.

| Mode | Execution | What counts as success |
| --- | --- | --- |
| Independent full frame | Two fresh models on the same frame, serial first, then concurrent with a shared CPU budget | A matched pair for every delivered cycle. Measures the price of avoiding pad dependence. |
| Fresh cascade | Pad first, then bag on an expanded crop from that same original frame | Both fresh. Count missing or wrong pad, crop loss and bag miss separately. Include bag-free frames when timing false triggers. |
| Tracked crop | Bag at 20 Hz with fresh pad detections at 10 or 5 Hz and updates in between | Only qualifies as 20 Hz bag predictions with tracked pad estimates. Log pad age, drift and time to reacquire. |

For the cascade, compare reference pad crops with predicted crops and full-frame inference.
Try 10%, 20% and 35% extra extent on **each side**. A frontal 1 m pad with a 185 mm bag
spans about 25 bag pixels at 192 with 20% margin per side, before rotation or foreshortening.
Use the same declared square crop rule at borders, record padding, and invert every corner
into original image coordinates. A tight crop changes context, so check for lost detections.
With multiple pads, define the selected target using a reviewed rule and log ambiguity.
Measure the cost of any extra crops. Avoid quietly scoring only the easiest pad.

On a lost, stale or ambiguous pad, invalidate the crop and reacquire on the next frame.
Log a missing result explicitly. Never replay an old detection as fresh. Evaluate full-frame
fallback only if it fits the measured budget. Report bag recall conditional on a correct crop
and unconditional end-to-end recall. Also record median and p95 center error, undirected angle
error modulo 180°, false positives per minute and longest miss streak. Center-only annotations
are eligible for center checks alone.

## Stage 3 · Export and time the actual system

- Freeze the original FP32 predictions at each input. Check NCNN FP32 first, then LiteRT
  INT8 on the surviving sizes. Add NCNN FP16 and ONNX Runtime FP32/INT8 where timing or
  accuracy justifies it. Verify operators and the actual precision on ARM. Keep a supported
  float artifact for comparison. For Ultralytics 8.4.234, NCNN and quantized LiteRT can
  disable the end-to-end head. Include decoding and any required rotated suppression.
- Calibrate each task and input policy separately on representative training images, including
  empty scenes, small targets and expected lighting. For crop inference use predicted crops
  from training data. Exclude validation and test families. Record sample IDs and calibration
  digest. Check predictions after conversion against the same-size float model in original
  coordinates, including blank images, multiple targets and angle wrap. Inspect unmatched boxes.
- Start with one camera acquisition and a latest-frame buffer of depth one. Stamp frame ID
  and monotonic capture time before preprocessing. Count overwritten frames. Measure capture
  age, preprocessing, each inference, decoding, tracking and publish time separately. Measure
  total capture-to-result time directly. Use matched timestamps for concurrent paths.
- On the Pi record model hashes, OS/runtime versions, camera mode, cooling, supply, CPU
  governor, thread counts, temperature and throttle flags before and after. Try serial
  inference with three and four threads, then independent models with 2+2 or 1+3 threads.
  Cap auxiliary thread pools. Include the actual application load and camera process.
- Warm up, replay the same clip at capture cadence, then run a live ten-minute soak on the
  finalists. Include sustained bag-present scenes so skipped second stages cannot inflate
  throughput. Report p50/p95/p99 latency, worst interval, delivered fresh pairs per second,
  time over 50 ms, longest gap, drops, stale outputs, CPU and memory. Repeat the winner
  after thermal stabilization.

**Proposed initial gate.** Require 20 fresh pairs/s over the measured interval, p99
capture-to-result latency at most 50 ms, no growing queue and no throttling. Report every
missed deadline separately. If the requirement is a hard deadline, any miss fails. A useful
engineering budget is 35 ms combined model time and 15 ms for everything else. These are
targets, not Pi measurements. Agree on tolerable orientation and position errors in the
application's units before deployment.

## Stage 4 · Spend compute only where the measurements point

| Observed failure | Next experiment |
| --- | --- |
| Small pads disappear at 192 | Compare 224/256 against a 192 fine-tune with distant and partly clipped pads. Keep deployment aspect ratios and reviewed negatives. |
| Pad found but bag clipped | Adjust margins, border handling and target selection. Check reference versus predicted crops before retraining. |
| Perfect crops work but predicted crops lose accuracy | Fine-tune the bag model using jitter drawn from measured pad errors. Include occasional full frames and negative pads. |
| Both float models work but INT8 loses quality | Check calibration and decoding first. Use QAT only if a tested deployment runtime consumes its graph. In the pinned release QAT export supports ONNX and TensorRT, with ONNX the relevant Pi candidate. |
| Both models are accurate but two fresh calls miss budget | Test tracked mode if permitted. If both must be fresh, compare one shared two-class OBB model after joint annotation. Treat missing labels as unknown. |
| Results already meet requirements | Freeze the winner with a known clip, launch configuration, parity checks and rollback artifact. Stop expanding the matrix. |

The deployment handoff should include a runnable Pi benchmark without training dependencies,
an exact preprocessing fixture, per-frame JSONL, a compact comparison and a record of
unsupported formats. Use the [Ultralytics Pi guide](https://docs.ultralytics.com/guides/raspberry-pi/)
for candidates only. A 640 px detection benchmark cannot predict dual-model OBB latency.
