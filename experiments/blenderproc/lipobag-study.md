# Lipobag asset screen

Run from a repository root with the landing artwork installed. The scripts can live together anywhere.
Use an empty output directory. Use Python with Pillow, NumPy and DejaVu Sans fonts for textures, then
Blender 4.2.1 in background mode. Replace the paths to both scripts below if needed.

```sh
out=outputs/experiments/lipobag-v0
python bag_textures.py "$out"
blender -b -t 2 --factory-startup --python-exit-code 1 -P bag_study.py -- "$out"
```

This standalone asset study tests silhouette and relative scale, not detector accuracy.
Three fixed mesh variants share a parametric parent. Local origin is the support surface, dimensions
are metres, and all bag faces are one mesh per variant. The trim and flap are texture details.
The warning label is a visual placeholder. No cloth simulation. In the packed Blender file set
both render and viewport visibility for exactly one Lipobag object, or none for a negative.
The distractors are simple placeholders. The images are hand-picked views, not a sampled dataset.

Suggested 100-scene quota: 36 bag on pad without props, 45 bag on pad with props off pad,
9 bag on pad with props on pad, 8 empty pad, 2 no pad and no bag. Enforce quotas on accepted
images. Test no-pad scenes with plausible clutter rather than relying on blank floors.
Before training: adapt to the optional harness, group all parts under one instance, verify
physical support and occlusion, export visible masks plus oriented boxes and reject invalid
edge cases. Separate source recordings before augmentation. No OBB labels in this study.
