"""Offline Lipobag scene plans and visible-mask OBB conversion."""
import json
import math
import random
from collections import Counter
from pathlib import Path
import tempfile

import cv2
import numpy as np

QUOTAS = {"clean": 36, "outside": 45, "inside": 9, "empty": 8, "bare": 2}
NEGATIVES = {"empty", "bare"}


def set_distractors(job, seed, policy, expanded):
    """Use independent random streams so switching props preserves the scene."""
    spec = job["bag"]
    kind = spec["kind"]
    spec.update(policy=policy, expanded=expanded)
    layout = random.Random(f"{seed}/layout")
    draw = random.Random(f"{seed}/props")
    if expanded:
        rng = random.Random(f"{seed}/appearance")
        spec["tint"] = rng.uniform(.71, 1.15)
        t = job["treatment"]
        if rng.random() < .25:
            t["view_degrees"] = rng.uniform(45, 63)
        if rng.random() < .30:
            job["casters"] = [dict(location=[rng.uniform(-.8,.3), -.4, .85],
                                    scale=[rng.uniform(.16,.55), 2.5, .04],
                                    visible_camera=False)]
        if spec["tile_m"] and rng.random() < .65:
            spec["lamp"] = [rng.uniform(-1,1),rng.uniform(-1,1),rng.uniform(2,3.5)]
        spec["blur"] = rng.choice([0,0,0,0,3,5])
        spec["jpeg"] = rng.choice([95,95,89,78,65])
    old = spec["props"]
    spec["props"] = []
    count = len(old)
    if kind == "empty" and layout.random() < .65:
        count = layout.randint(1, 3)
    occupied = [spec["center"]] if spec["variant"] else []
    for i in range(count):
        for _ in range(200):
            pos = [layout.uniform(-.385,.385) for _ in range(2)]
            if kind == "outside":
                pos[layout.randrange(2)] = layout.choice([-1,1])*layout.uniform(.615,.74)
            if all(math.dist(pos, other) > .22 for other in occupied):
                break
        else:
            raise ValueError("Could not separate distractors")
        occupied.append(pos)
        easy = draw.choice(["cord", "cone", "roll"])
        medium = draw.choice(["remote", "pack"])
        hard = draw.choice(["phone", "case"])
        p = draw.random()
        if policy == "legacy":
            prop = old[i]["kind"] if old else draw.choice(["phone","pack","cord","case","remote"])
        elif policy == "distinct":
            prop = easy
        elif policy == "balanced":
            # Bound the chance of a lookalike in wide views.
            prop = easy if p < .60 else hard if p >= (.96 if spec["span"] > 2 else .88) else medium
        else:
            raise ValueError("Unknown distractor policy")
        spec["props"].append(dict(kind=prop, center=pos, yaw=layout.uniform(-180,180),
                                  scale=layout.uniform(.82,1.05), tone=layout.uniform(.55,1.15)))


def context_visible(spec, placement):
    """Require every planned prop and pad to have measured visible support."""
    pixels = placement["context_pixels"]
    props, panels = placement["props"], placement["panels"]
    return (len(pixels) == len(props) + len(panels)
            and all(pixels.get(name, 0) >= spec.get("prop_min_pixels", 40) for name in props)
            and all(pixels.get(name, 0) >= 40 for name in panels))


def plan_jobs(jobs, seed, names, artwork_sha, policy=None, expanded=False, *, resolution=(512, 512)):
    if len(jobs) != sum(QUOTAS.values()) or not names:
        raise ValueError("Expected 100 ordinary jobs and a non-empty baked library")
    choices = list(Counter(QUOTAS).elements())
    random.Random(seed).shuffle(choices)
    bag_names = sorted(names)
    random.Random(seed + 1).shuffle(bag_names)
    positive = 0
    for index, (job, kind) in enumerate(zip(jobs, choices, strict=True)):
        rng = random.Random(f"{seed}/bag/{index}")
        angle = rng.uniform(-180, 180)
        span = rng.uniform(1.48, 2.65) if kind == "outside" else rng.uniform(.80, 2.25)
        negative = kind in NEGATIVES
        radius = rng.uniform(.035, .24)
        direction = rng.uniform(0, math.tau)
        panel = dict(center=[.5 + radius*math.cos(direction), .5 + radius*math.sin(direction)], angle=angle, artwork_index=0,
                     source_sha256=artwork_sha, fraction=1/span)
        spec = dict(kind=kind, span=span, variant=None, angle=angle, props=[],
                    tile_m=rng.choice([None, None, .45, .50, .60]),
                    tile_yaw=rng.uniform(0, math.pi/2), fabric=rng.uniform(.30, .56))
        if not negative:
            spec.update(variant=bag_names[positive % len(bag_names)],
                        face=rng.choice(["bottom"]*7 + ["front", "back", "top"]),
                        yaw=rng.uniform(-180, 180),
                        center=[rng.uniform(-.305, .305) for _ in range(2)])
            positive += 1
        if kind in {"inside", "outside", "bare"}:
            side = rng.choice([-1, 1])
            if kind == "inside":
                side = -1 if spec["center"][0] >= 0 else 1
            offset = {"outside": .63, "inside": .305, "bare": .19}[kind]
            for row, prop in enumerate(rng.sample(["phone", "pack", "cord", "case", "remote"], rng.randint(1, 3))):
                spec["props"].append(dict(kind=prop, center=[side*offset, -.24+.24*row+rng.uniform(-.02,.02)],
                                          yaw=rng.uniform(-180, 180)))
        spec["prop_min_pixels"] = min(40, math.ceil(40 * math.prod(resolution) / 512**2))
        job.update(bag=spec, benchmark=False, reference_scene_index=None, casters=[],
                   scene=dict(objects=[] if kind == "bare" else [panel], negative=negative))
        job["treatment"].update(view_degrees=rng.uniform(2, 49),
                                noise_std=rng.choice([0, .006, .012, .022]),
                                roughness=rng.uniform(.34,.78),
                                camera_azimuth_degrees=rng.uniform(-180, 180),
                                camera_roll_degrees=rng.uniform(-180, 180),
                                uv_rotation_degrees=rng.uniform(0, 360),
                                exposure_ev=rng.uniform(-.35, .65))
        if policy:
            set_distractors(job, f"{seed}/{index}", policy, expanded)


def prepare_bags(config_path, library, output, *, policy=None, expanded=False):
    from .blender_pilot import load_config, prepare
    from .scene_presets import load_preset
    config = load_config(config_path, procedural=load_preset("open"))
    treatment = config.treatments[0]
    if (config.width_metres != 1 or config.camera_study or treatment.wear
            or treatment.occluder or config.scenes != 100 or config.scene_offset):
        raise ValueError("Use the 100-scene, 1 m pad preset without wear, occluders or camera studies")
    with tempfile.TemporaryDirectory() as directory:
        resolved = Path(directory)/"config.json"
        resolved.write_text(config.model_dump_json())
        return prepare(resolved, output, bag_library=Path(library).resolve(),
                       bag_policy=policy, expanded=expanded)


def visible_obb(mask):
    if mask.ndim != 2 or not mask.any():
        raise ValueError("Expected one non-empty silhouette")
    height, width = mask.shape
    rows, columns = np.nonzero(mask)
    hull = cv2.convexHull(np.column_stack((columns, rows)).astype(np.float32)).reshape(-1, 2)
    offsets = np.array([[0,0], [1,0], [1,1], [0,1]], dtype=np.float32)
    cells = (hull[:, None, :] + offsets).reshape(-1, 2)
    rect = cv2.minAreaRect(cells)
    corners = cv2.boxPoints(rect).astype(float) / [width, height]
    if min(rect[1]) < 3 or corners.min() < -1e-6 or corners.max() > 1+1e-6:
        raise ValueError("Degenerate or clipped OBB; do not clamp the rectangle")
    corners = np.clip(corners, 0, 1)
    start = np.lexsort((corners[:, 0], corners[:, 1]))[0]
    return np.roll(corners, -int(start), axis=0)
