# Detector workflow

Start with [the Pi results](../../docs/experiments/pi5-v1.md) and [device instructions](pi5/README.md).
The generator owns synthetic geometry and masks. The [independent package](../../packages/vision_runs/README.md)
owns dataset and prediction identities and the optional training adapter. This directory owns
task-specific curation, deployment and measurement. See the [design record](../../docs/proposals/vision-workflow.md).

## Replay from a study archive

For a public example use [synthetic replay](../../packages/vision_runs/examples/README.md). For private studies first [configure storage](STORAGE.md).

Run from the root. Raw media and weights stay under ignored outputs. A clean checkout can
run the tests without these files. The importers expect pad-next and experiments/lipobag-v3
archives from the original studies. Use a fresh directory for a new attempt.

```sh
export PYTHONPATH="$PWD/packages/vision_runs/src:$PWD/experiments/detectors/pi5"
out="${VISION_OUTPUT_ROOT:-outputs}/experiments/pi5-replay"
mkdir -p "$out"
python experiments/detectors/registry/baselines.py "$out/replay"
python -m vision_runs replay "$out/replay/pad.dataset.json" "$out/replay/pad.run.json"
python -m vision_runs compare "$out/replay/nano320.dataset.json" "$out/replay/nano320.run.json" "$out/replay/small448.run.json"
```

The private preservation utility captures the old lipobag-study overlay plus ignored scripts
and fingerprints. It requires that original checkout. Never publish its raw ZIP or inventory.

## Reproduce the screen

1. With Pillow installed run `python experiments/detectors/edge/stage.py "$out"`.
   Verify both dataset hashes against the report. Transfer the three ZIPs to a clean worker
   alongside the edge scripts, pad192.json, pi5/detector.py and installed vision_runs. Keep the package revision,
   environment and console logs with the run. Extract trusted inputs only.
2. On an L4 worker with Ultralytics 8.4.234, NCNN and pnnx 20260526, run these commands
   from that staging directory. The screen extracts the archives. The 384 bag reference uses
   a 320 pad. Never count its pad predictions as a separate 384 test.

```sh
python screen.py
python convert.py ncnn-32-192 ncnn-32-224 ncnn-32-256 ncnn-32-320
python -m vision_runs train pad pad.pt pad192.json tune
python tuned.py
```

3. Use a separate CPU environment with Ultralytics 8.4.234, litert-torch 0.10.0,
   ai-edge-quantizer and ai-edge-litert. Run
   `JAX_PLATFORMS=cpu CUDA_VISIBLE_DEVICES="" python convert.py litert-8-192 litert-8-256`.
   The calibration YAML deliberately points both keys at training images. Keep it away from evaluation.
4. Return results/, models/, tune/ and logs to the same ignored attempt directory.
   From the repository root run the following with NumPy, OpenCV, NCNN and ai-edge-litert.

```sh
python experiments/detectors/edge/score.py "$out"
python experiments/detectors/edge/negative.py "$out"
python experiments/detectors/edge/sweep.py "$out"
python experiments/detectors/edge/package_pi.py "$out"
```

The negative probe depends on the original ordered candidate list. Review thumbnails again
if its contents change. The kit excludes recordings, private archives and training data.
The benchmark needs only the selected runtime plus NumPy and OpenCV.

The first private kit predates the export-time dataset and calibration digests.
Use that verified kit directly for the initial device trial. Re-export before
building a new kit. The current packager rejects incomplete legacy records.
The calibration digest covers the supplied training list. Runtime sampling
and per-operator precision still require separate verification.

On a separate export worker start in an empty directory with all three trusted
stage ZIPs. The screen extracts missing input directories and checks the train
and validation hashes and field frame roster before export. Replace incomplete
staging directories with a fresh attempt. Keep the original pad.zip and bag.zip
beside the model records for kit assembly. Each exported model must match the
checkpoint in its source archive. The kit manifest covers models.json as well
as the runtime files.

NCNN screening requests FP32 and disables FP16 runtime options. Historical
ncnn16 files used reduced-precision weight storage. They provide no FP16 speed
measurement. New exports reject that option. Baseline and tuned records include
a zero-input raw-head check, installed tool versions, coordinate and suppression
settings and an explicit unmeasured parity status. The first NCNN weight tag
and LiteRT INT8 tensor count are sanity checks. Neither certifies precision
throughout the graph. Compare predictions separately before deployment.
