# vision-runs

Python 3.11+ package with no generator imports. Install with `pip install ./packages/vision_runs`.
Use `python -m vision_runs --help` or the installed `vision-runs` command.
The lock covers replay. Install the recipe's Ultralytics version separately in the training environment.

- `replay DATASET RUN --threshold 0.25` verifies hashes, complete image coverage,
  class membership and geometry. It counts predictions, including empty frames.
- `compare DATASET RUN_A RUN_B` checks both receipts against the same snapshot.
  The output describes counts. Use a task scorer for precision and recall.
- `train ROOT WEIGHTS RECIPE NEW_OUTPUT` checks the snapshot and input bytes, writes explicit
  train and validation lists, then runs the optional Ultralytics adapter. Use a fresh output
  for each attempt. Read status.json for effective settings, duration and checkpoint digest.
  Run trusted recipes and weights only. Distributed training and automatic resume are out of scope.

A v1 snapshot binds task, ordered class names and IDs to image hashes, split and group.
Use the recording or augmentation family for the group. Training expects exactly one images/SPLIT/ID.jpg or images/SPLIT/ID.png
and labels/SPLIT/ID.txt under ROOT, snapshot.json, and positive or negative truth states.
Train and validation omit review and test rows. A v1 prediction receipt includes each ID once.
Coordinates are normalized in original image space. Use XYXY for detect or four cyclic corners
for OBB. Corners may extend outside the image. Scores are probabilities. Hashes establish
consistency only, so keep the original inputs and recipe with the run.

Try the [synthetic replay example](examples/README.md) without private data or ML dependencies.

## Optional private storage

The CLI accepts local paths. No account, cloud SDK or environment variable is required.
Use `python -m vision_runs verify /path/to/SHA256SUMS` to verify a trusted
sha256sum manifest with two spaces between digest and relative filename.
The detector archive scripts use `VISION_OUTPUT_ROOT` for their input tree,
defaulting to `outputs` in the current directory. Point it at an extracted
directory on disk, a mounted folder or a copy on a Colab worker. Keep the
mount path, IDs, credentials and all private manifests outside source control.

Install Pillow for the historical importer. The independent example needs only Python.

Use regular staged image and label files. Symlinks below the dataset root are rejected
so the trainer sees the same label siblings that were verified. Set one explicit
device (CPU by default). The adapter owns the model, data, output name and fresh run.
Omit resume and other path overrides from recipe arguments.

State `mirror_safe` at the top level of a recipe. Ultralytics flips half of the
training images left-right unless `fliplr` is 0, and keeps their labels. That is
wrong for objects such as dials, where the mirror image shows another reading.
Set `mirror_safe` to true if flips keep the label. Otherwise training prints a
warning and stores it in the status record. The setting never changes the flips.

Training rejects repeated content in train and validation, including within a
split. Replay allows repeats inside one split for historical receipts. Use
`cpu`, `mps`, a nonnegative GPU index or `cuda:N` for a single device.
The training status includes hashes of the installed package sources and, for
a source checkout, the replay lock, Git revision and package patch digest when
available. The selected epoch is one-based and follows the Ultralytics best
fitness save event. A missing event leaves the epoch null. Failed attempts
after input validation retain a traceback. Keep status files private because
they can contain paths. Archive the ML environment and billing record separately.
