# Lipobag BlenderProc pilot

Follow the BlenderProc README for
the Python environment, Blender 4.2.1, BlenderProc 2.8 and local scene resources.
Edit the paths in config.json for the reference pool, artwork, materials and skies.
Those resources are external to the kit. Use an existing baked library or build it offline
following [the library instructions](lipobags.md). Use fresh output directories and keep the library in place.

```sh
export PYTHONPATH="$PWD/src"
pilot=scripts/blenderproc_pilot.py
study=outputs/experiments/bag-study
python "$pilot" prepare --config config.json --bag-library library --bag-policy balanced --bag-expanded --output-dir "$study"
python "$pilot" render --output-dir "$study" --blenderproc .cache/blenderproc-venv/bin/blenderproc --blender-install-path .cache/blender
python "$pilot" export-obb --study "$study" --output-dir obb
```

The seeded 100-scene pilot has 36 clean positives, 45 with props off the pad, 9 with
props on it, 8 empty pads and 2 cluttered scenes without a pad. Only bags are targets.
The face field describes the support face. The phone, cable, pack, zip case and remote are simplified
stand-ins. Scenes use one pad design, three PBR grounds plus a procedural tiled floor and the open environment preset.

The renderer and exporter both require at least 40 visible pixels per pad.
At 512×512 each prop also needs 40 pixels. Smaller frame areas scale the prop
minimum proportionally, rounded up (10 pixels at 256×256). Larger frames retain
the 40-pixel minimum. Each new job records `prop_min_pixels`. Older jobs without
this field retain the 40-pixel requirement. Inspect `context_pixels` in rejected
attempts to distinguish an off-camera prop from one just below the minimum.
A rejected job prevents export of the batch.
Export takes the render coordinator lock and freezes the complete study in
`obb-export.json` before publishing. If publication is interrupted, retry export
to a fresh directory. Adding or replacing scenes requires a new study.

Each positive label contains class 0 and four normalized corners around the visible
mask pixel cells. The rectangle has no heading. Negative text files are empty.
NPZ files retain visible and full masks. The manifest records placement, lighting,
camera and split. The 80/20 split shares assets and is for pipeline checks only.
Keep real evaluation separate. This experiment uses export-obb instead of the pad exporter.

## Second screen

Bake eight seeded extras with `--extra 8 --seed 42` in addition to the 12 named shapes.
This version uses baked crease and weave shaders with sampled surface roughness. Camera
placement samples a radial displacement of 3.5–24% of the frame. On retries the view
widens and the pad moves towards the optical axis. Actual framing therefore depends on
the visibility policy. Tile size and rotation are in each bag plan. When tile_m is set
the tile shader replaces the selected PBR appearance. The support surface remains flat.
The lighting uses the existing environment and shadow renderer. No measured material
parameters or real camera calibration were available.

For the larger study run 10 independent batches with seed 121226 + 1000 × batch index.
Each batch has its own sealed study and an 80/20 split. Archive the masks and labels
alongside quality-94 JPEGs converted from the lossless render. Prefix IDs by batch and
keep each manifest. The original file hashes refer to the render outputs, jpeg_sha256 to
the distributed JPEG. Verify the distributed images against those hashes.

Use [the sample configuration](lipobag.example.json) with local asset paths.
The pilot uses the open preset. Choose legacy, distinct or balanced for matched prop
layouts. The expanded option adds camera, lighting and blur variation and requires a
policy. Omit both flags to retain the initial pilot. Invoke the bake scripts from
experiments/blenderproc. Keep generated libraries outside the source directory.
