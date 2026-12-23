# Pad identity study v2

A pad location alone cannot supply the dimensions for pose. Roboflow Base da CBR v4
kept the two categories, but the historical assembly merged them and the synthetic
training data used one class too. The resulting v1 checkpoint is useful for
initialization and cannot report identity.

[Restore the archives](../../experiments/detectors/README.md#two-class-pad-workflow)
before training. ID 0 is the square landing base and ID 1 the rectangular takeoff
base. The archival migration recovered 10,050 boxes across the full source pools.
Training used 4,096 frames with 2,488 landing and 1,656 takeoff boxes, including
605 empty frames. Real validation used 180 curated images with 266 labels.
The Roboflow test split remained sealed.

**The validation photos are not independent of training.** The split separated
files by name, but both sides come from the same capture sessions. A later check
masked the pads and matched the backgrounds. It linked 134 of the 180 validation
photos to a training photo at 15 or more consistent points, 120 at 25 and 83 at
50. Inspected pairs showed the same scene. The sealed test split has the same
problem, with 57 of 111 photos linked at 15 points. Treat the scores below as
optimistic and use them to compare exports, not to estimate field performance.

## Training

Ultralytics 8.4.234 transferred 354 of 366 named parameter tensors from the
single-class checkpoint. The twelve changed tensors were classification layer
weights and biases. This was a single fine-tune, with no scratch control.
The T4 run used 70 epochs, seed 1212, AdamW, batch 160, initial learning rate
0.0008, cosine decay, 256 px nominal input, multi_scale 0.40, mosaic 0.08,
scale 0.33, translation 0.09 and rotation ±25°. The selected epoch was 67.
The checkpoint SHA-256 is `953b4b143394a33a97a783d712cc24af57466d57a9d9d4a2d1ed641ccd1d98d2`.

## Development results

Each row uses confidence ≥0.60. Greedily match in descending confidence to the
highest-IoU unmatched label at IoU ≥0.50 before checking identity. A passing
crop has the correct identity and covers at least 98% of the visible label box
with 20% padding per side, clipped to the source frame. All pads count. Some
visible pads lack labels, so extras need manual review. The 20 grass frames
are a small correlated negative probe. These are model selection results.

| Runtime | Landing /195 | Takeoff /71 | Swaps | Misses | Extras | Crops /266 | Grass alarms /20 |
|---|---:|---:|---:|---:|---:|---:|---:|
| litert96 | 136 | 59 | 3 | 68 | 0 | 195 | 0 |
| litert128 | 166 | 66 | 1 | 33 | 0 | 232 | 0 |
| litert160 | 182 | 68 | 0 | 16 | 1 | 250 | 0 |
| litert192 | 189 | 68 | 1 | 8 | 1 | 257 | 1 |
| litert256 | 193 | 70 | 0 | 3 | 3 | 263 | 0 |
| ncnn96 | 134 | 63 | 4 | 65 | 0 | 197 | 0 |
| ncnn128 | 166 | 68 | 2 | 30 | 0 | 234 | 0 |
| ncnn160 | 183 | 69 | 0 | 14 | 1 | 252 | 0 |
| ncnn192 | 189 | 68 | 1 | 8 | 2 | 257 | 0 |
| ncnn224 | 191 | 70 | 0 | 5 | 2 | 261 | 0 |
| ncnn256 | 193 | 70 | 0 | 3 | 4 | 263 | 0 |
| ncnn320 | 195 | 70 | 0 | 1 | 5 | 265 | 0 |

LiteRT uses INT8 calibration from 640 training frames. NCNN uses FP32.
Keep mission selection separate and reject ambiguous designs before pose.
Real metric pose, motion robustness and the ROS 2 target of 20 fresh results/s
with detector p99 ≤25 ms on Pi 5 still require hardware testing.

## Field comparison and pose limits

Start with LiteRT 256 at 0.60. It preserved the same 263 correct validation
targets as the native checkpoint. Use LiteRT 192 at 0.70 for a lower-resolution
comparison. Raising that threshold removed one swap and one unmatched box on
validation, with 14 misses instead of eight. Recheck on independent recordings.

In a diagnostic replay of 208 synthetic pinhole scenes, the 256 model supplied
the predicted design to a separate geometric solver. The solver accepted 97 of 98
fully visible scenes at 0.5–6 m slant range and 39 of 40 at 8–10 m. It rejected
all 70 clipped scenes, including four takeoff pads classified as landing pads.
This is a reason to keep the geometry check. It cannot guarantee correct identity.

For the 97 accepted nearer poses, median 3D position error was 0.093 cm with
ideal intrinsics. Holding measured corners fixed and increasing both focal lengths
by 2% raised that median to 6.38 cm. Moving the assumed principal point 10 pixels
right instead raised it to 4.50 cm. The study used clean artwork, known dimensions
and ideal optics. Calibrate at the actual capture resolution and crop before
assessing metric position on real pads.
