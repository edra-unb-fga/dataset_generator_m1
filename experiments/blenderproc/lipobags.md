# Lipobag static asset library · v1

Open lipobags.blend to inspect all 12 packed Blender assets. Grid locations are only for browsing.
Each bag is a single manifold mesh with five materials and a support origin at local Z=0.
The meshes share topology; the parent envelope is 185 × 75 × 60 mm. Deformed dimensions vary.
The flap and stitching are texture detail, not moving parts. These are visual hypotheses, not a
calibrated distribution of real deformations. No cloth simulation or procedural mesh generation
is needed at scene-render time.

## Use in a Blender scene

Extract the bundle, make its directory importable in Blender Python, then:

```python
from bag_library import BagLibrary
bags = BagLibrary("/path/to/extracted/bundle")
obj = bags.place("waisted", (0.12, -0.08, 0.003), yaw_degrees=35, resting_face="bottom")
```

Coordinates are metres in world space. Position Z is the supporting surface height, not the bag
center. Bottom, front, back and top are available as lowercase resting faces. The loader uses the
lowest transformed vertex; it does not solve physical stability or collision. Reuse one library per
scene and recreate after a reset. Instances share immutable mesh data. Assign distinct instance IDs
for multi-bag scenes. See lipobag-pilot.md for scene sampling and OBB export.

## Bake again, offline

From the extracted folder with Blender 4.2.1, Python with Pillow, NumPy, and DejaVu Sans fonts:

```sh
python bag_textures.py new-library
blender -b -t 2 --factory-startup --python-exit-code 1 -P bake_bags.py -- new-library --recipes lipobags.json --extra 4 --seed 42
blender -b -t 2 --factory-startup --python-exit-code 1 -P preview_bags.py -- new-library
```

Use a fresh output folder. Omit --extra for just the named recipes. Add a new lowercase key in
lipobags.json to define a permanent shape, e.g. "soft-right": {"flatten": 0.1, "pinch": 0.15,
"center": 0.5, "width": 0.32, "bend_mm": 3}. Copy a generated variant's parameters from
catalog.json to preserve it under a new name in a future recipe set. Avoid duplicate geometry.
Seeded extras are keyed by seed and index, independent of recipe order. The binary .blend may
differ between bakes; compare vertices_sha256 for positions, not the library hash.

- flatten: overall height reduction; pinch: local height loss; squeeze: local width loss.
- center and width: fold position and extent along the normalized length (-1 to 1).
- slope: shift the fold across the depth. taper: bias height toward one end.
- twist: raise opposite corners; bend_mm: bow the long axis sideways.
- belly_mm, bulge_mm and wrinkle_mm: crown, side fullness and ripple amplitudes in mm.

Ranges and defaults live in bag_asset.py. Checks reject unknown controls, duplicate names or
geometry, open edges, self-intersections, and inconsistent normals. Inspect silhouettes before
admitting extra shapes to a dataset. The preview command checks four resting poses per asset
and renders one comparable view from the packed file. No Colab or BlenderProc install required.
