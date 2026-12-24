# Your first object

Go from one picture of a flat object to a labelled training dataset. You need no Python code and no copy
of this repository. The automated tests run the files and commands on this page as written, with smaller images.

## 1. Install

Install [uv](https://docs.astral.sh/uv/), then the generator:

```bash
uv tool install git+https://github.com/edra-unb-fga/dataset_generator_m1
```

If you work inside a checkout, use `uv run python -m dataset_generator_m1` in place of
`dataset-generator-m1`.

## 2. Add your pictures

Make a new folder with this layout, and run every command from it:

```text
my-dataset/
  badge.yaml
  foregrounds/
    badge.png
  backgrounds/
    floor-1.jpg
    floor-2.jpg
    floor-3.jpg
```

- **Object:** a front view of something flat, such as a sign, label or marker. Save it as a PNG with a
  transparent background. Without transparency, the whole rectangle counts as the object.
- **Backgrounds:** photos of surfaces where the object could lie, taken from straight above, without the
  object in them. Three is enough to try the tool. Use many more for a real dataset.

## 3. Describe the object

Save this as `badge.yaml`:

```yaml
schema_version: 1
name: badge
classes: [badge]
```

This file is the object's **family**. `name` uses lowercase letters, digits and hyphens. `classes` lists what
the detector should tell apart, in the order of their class numbers.

A picture's class is its file name, or its first folder if it is inside one. For more classes or more
pictures per class, use folders:

```text
foregrounds/
  stop/photo-1.png
  stop/photo-2.png
  go/photo-1.png
```

with `classes: [stop, go]`.

## 4. Create and check the settings

```bash
dataset-generator-m1 configure --family badge.yaml --output dataset.yaml --display quiet
dataset-generator-m1 validate --config dataset.yaml
```

`dataset.yaml` now selects a setting for each part of the generator. To change a value, add it under
`inline`. For example, to choose object sizes and add empty images, which can reduce false alarms:

```yaml
inline:
  run: {label: badge, negative_fraction: 0.1}
  sampling: {foreground_size: [0.10, 0.25], instances_per_image: [1, 2]}
```

If your pictures are in other folders, `configure` reports the missing folder but still saves the file. Then
set both folders under `inline`:

```yaml
  assets:
    backgrounds: {paths: [../photos/floors]}
    foregrounds: {paths: [../artwork]}
```

`foreground_size` is the object's longest side as a fraction of the image width. Match it to what your
camera will see. [Configuration](CONFIGURATION.md) explains the other settings.

## 5. Generate and look

```bash
dataset-generator-m1 generate --config dataset.yaml --num-images 40 --output-dir pool --workers auto --display plain
dataset-generator-m1 run inspect pool
```

Open `pool/qa/index.html` and check that the boxes and outlines fit the object. To add images later, repeat
the command with a larger `--num-images` and `--resume`.

## 6. Export for training

```bash
dataset-generator-m1 export --pool pool --splits train=0.8,val=0.2 --output-dir dataset
```

`dataset/data.yaml` is ready for YOLO training tools. Add `--task segmentation` for outlines instead of boxes.

These splits share the same picture and backgrounds, so good validation scores do not show that the detector
works on real photos. Test it on real photos that you did not use for training. To keep backgrounds
separate between splits, see [source partitions](SOURCE_PARTITIONS.md).

## Optional family settings

Add these to the family file only if the defaults do not fit:

```yaml
rotation:
  angle_degrees: [-15.0, 15.0]   # default: any angle
annotation:
  default_mask_semantics: full   # default: visible, which leaves out covered parts in outlines
class_mapping:                   # default: file name or first folder
  - {pattern: '^signs/(?P<shape>[a-z]+)_\d+$', class_template: '{shape}'}
```

A `pattern` is a regular expression for the picture's path inside `foregrounds/`, without its extension.
Every picture must match exactly one rule. The names `landing`, `landing-pad` and `manometro` belong to the
built-in families. After you change `classes`, start a new pool.

3D objects need the separate [BlenderProc pilot](BLENDERPROC_COMPARISON.md).
