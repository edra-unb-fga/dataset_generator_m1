# Raspberry Pi 5 dual-detector benchmark

Copy this directory to a 64-bit Linux Pi. Run the commands here with Python 3.10+
and a compatible CPU wheel for each selected runtime. No Torch, Ultralytics, display
or project installation is needed. Keep results outside this directory.

```sh
python3 -m venv ~/pi-bench
. ~/pi-bench/bin/activate
python -m pip install numpy opencv-python-headless ncnn
# For LiteRT install ai-edge-litert or tflite-runtime for your Python and platform.
python -m unittest -v
python benchmark.py --help
```

Use a new output filename for each run. A decimal source selects an OpenCV camera
index (default 0). For a camera exposed through V4L2, verify the negotiated mode
and buffering on the device. Other sources are prerecorded files paced at metadata
FPS or the supplied `--fps`. The camera treats this flag as a requested rate.
Stop with Ctrl-C, EOF or a delivered frame limit.

```sh
python benchmark.py --source clip.mp4 --mode pad --pad pad_ncnn_model --output ~/pad.jsonl
python benchmark.py --source clip.mp4 --mode bag --bag bag.tflite --output ~/bag.jsonl
python benchmark.py --source clip.mp4 --mode serial --pad pad_ncnn_model --bag bag_ncnn_model --output ~/serial.jsonl
python benchmark.py --source 0 --fps 20 --frames 12000 --mode parallel --pad pad_ncnn_model --bag bag_ncnn_model --pad-threads 1 --bag-threads 3 --output ~/parallel.jsonl
python benchmark.py --source clip.mp4 --mode fresh --pad pad_ncnn_model --bag bag.tflite --margin 0.2 --output ~/fresh.jsonl
python benchmark.py --source clip.mp4 --mode fresh --pad pad_ncnn_model --bag bag.tflite --pad-class landing_base --margin 0.2 --output ~/fresh-landing.jsonl
python benchmark.py --source clip.mp4 --mode tracked --pad pad_ncnn_model --bag bag.tflite --every 4 --max-age-ms 200 --output ~/tracked.jsonl
```

## Model and geometry contract

Use matching `--pad-size` and `--bag-size` for the respective exports (each defaults
to 192). Target Ultralytics 8.4.234 batch-one square stride-32 YOLO26 raw outputs
with end-to-end and embedded NMS disabled. Supply a directory with one NCNN
`.param` and matching `.bin`, the param path itself, or a LiteRT `.tflite` file.
NCNN uses RGB CHW with Vulkan and FP16 options disabled. LiteRT uses RGB NCHW or NHWC,
per-tensor int8/uint8 or float32 I/O and normalized box coordinates. Quantization
uses rounded, saturated values. Check graph precision and parity separately.

The one output has one anchor per grid cell across strides 8, 16 and 32, in either
channel order. Two-class pad models emit raw non-end-to-end outputs of shape `(6, N)`
in NCNN (pixel coordinates) and `(1, 6, N)` in LiteRT (normalized box coordinates),
with `cx`, `cy`, `w`, `h` followed by class scores for `0: landing_base` and
`1: takeoff_base`. Each anchor selects `argmax` class and score, applies class-aware
suppression (`score > --conf` (0.25), `IoU > --iou` (0.7) within each class, global
top 300 sorted by descending score), clips boxes to the frame, and emits
`{"xyxy": [...], "score": ..., "class_id": 0|1, "class_name": "landing_base"|"takeoff_base"}`.
Legacy single-class 5-channel pad models (`(5, N)` or `(1, 5, N)`) remain supported and
emit `class_id: null` and `class_name: "pad"` rather than being mapped to `landing_base`.

Bag models keep the 6-channel OBB layout (`cx`, `cy`, `w`, `h`, score, angle in radians),
emit `xywhr`, `score` and unclipped `corners`, and use geometric `rotated_iou`
suppression. Other heads, multiple outputs, custom strides, rectangular shapes, per-axis
I/O and end-to-end exports (such as `(1, 300, 6)`) are unsupported. The square letterbox
uses rounded dimensions, linear resize, odd extra padding on the right/bottom, gray 114
and RGB divided by 255. See the exact pixel fixture in `test_benchmark.py`. Inversion
uses the uniform gain and actual left/top padding. Ultralytics probabilistic rotated
suppression can give different results. Compare before deployment.

## Execution and interpretation

- Serial and parallel run both models on one original frame. The inference thread
  budget defaults to four per serial call or two per concurrent model. OpenCV
  processing and common auxiliary pools request one thread. Capture and driver
  threads are additional. Verify actual CPU use and overlap on the chosen build.
- Fresh and tracked require a unique pad target (`--pad-class`: `any`,
  `landing_base`, or `takeoff_base`, default `any`). Center a square on the selected
  box, expand the longer dimension by the margin on each side, round size up and origin
  down, and pad outside the frame with 114. Log origin, side, padding, `pad_class_id`,
  and `pad_class_name`. All raw pad detections remain in `pad.boxes`. Filtering by
  `landing_base` or `takeoff_base` rejects legacy 5-channel pad models. A missing,
  ambiguous or lost target skips the bag, clears `pad_class_id`/`pad_class_name`, and
  forces detection on the next frame.
- Tracked refreshes at least every N source IDs (default 2) or on reaching the
  age limit, whichever comes first. Between detections, sparse Lucas-Kanade flow
  estimates median translation with an inlier check. It cannot model scale or
  rotation and may drift. Pad age measures capture time since the last detection.
- Five black-frame warmups per model precede capture by default. JSONL starts
  with settings, runtime versions and model hashes. Each frame logs its ID,
  dimensions, monotonic capture timestamp, cumulative overwritten slots, stage
  timings, detections and crop metadata. A null model means skipped. Empty boxes
  mean it ran without detections. A fresh pair requires one freshly selected pad
  and at least one same-frame bag. This count includes late pairs and says
  nothing about correctness or association. Check annotations separately.
- Capture time is software delivery after read or paced release. Driver queues,
  sensor exposure and video decode precede it. Read duration is logged separately.
  Age measures waiting in the depth-one buffer. Result time includes that wait.
  Inference includes tensor conversion and output copy. Publish measures payload
  serialization. Latency runs from capture to JSONL handoff, excluding timing
  fields and file flush. Flush can affect the next frame. Parallel stages overlap.
- The final summary includes latency percentiles, misses over 50 ms, longest
  interval and fresh-pair gap (including run boundaries), delivery rates,
  `pad_class_counts` across pad inferences, process CPU (100% per core) and Linux
  peak RSS. Drops count overwritten slots only.

  A pending frame at stop is separate. Check bag execution counts and per-frame
  misses before comparing throughputs. Record camera settings, power, cooling,
  governor, temperature and throttle flags separately before and after each run.

Example two-class pad payload in a `--mode fresh --pad-class landing_base` frame and summary:

```json
{"pad":{"boxes":[{"xyxy":[120.0,60.0,280.0,220.0],"score":0.91,"class_id":0,"class_name":"landing_base"},{"xyxy":[380.0,140.0,560.0,320.0],"score":0.86,"class_id":1,"class_name":"takeoff_base"}]},"pad_status":"fresh","pad_class_id":0,"pad_class_name":"landing_base"}
{"type":"summary","pad_class_counts":{"landing_base":1,"takeoff_base":1}}
```
Synthetic tests exercise software behavior only. See the
[study proposal](../../../docs/proposals/pi5-dual-detector.md) for parity,
accuracy and sustained hardware checks.

Use `dual_inference_hz` for throughput even on empty scenes. Both networks must
have run on that frame. `fresh_pairs_s` also requires a unique detected pad and a
nonempty bag result. Neither counter verifies correctness against annotations.

## Historical dual-detector kit (single-class pad)

From the extracted pi5-kit directory, install the dependencies above, including
`ai-edge-litert` for the quantized model. The exports come from Ultralytics
8.4.234. See [Ultralytics licensing](https://www.ultralytics.com/license) before redistribution.
The 256 pad and 192 bag operate independently on the same full frame. Start with
serial, then test parallel with two threads each. The candidate thresholds are
development settings. Replace `--source 0` with a representative video for replay.

```sh
sha256sum -c SHA256SUMS
python benchmark.py --source 0 --fps 20 --frames 12000 --mode serial \
  --pad litert8_256/pad/pad_int8.tflite --pad-size 256 --pad-conf 0.4 \
  --bag litert8_192/bag/bag_int8.tflite --bag-size 192 --bag-conf 0.5 \
  --output serial-int8.jsonl
python benchmark.py --source 0 --fps 20 --frames 12000 --mode parallel \
  --pad ncnn32_256/pad --pad-size 256 --pad-conf 0.4 \
  --bag ncnn32_192/bag --bag-size 192 --bag-conf 0.5 \
  --output parallel-ncnn.jsonl
```

Repeat both modes on each runtime with fresh output names. For a cheaper pad
test change the pad directory to the corresponding 192 export and set
`--pad-size 192`. Keep all four CPU cores available and record cooling and
throttling. An unsupported wheel is a runtime limitation to report.
