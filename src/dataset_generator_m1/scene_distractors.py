"""Unlabeled flat objects that share the target plane; no imported assets or physical shadows."""
from dataclasses import dataclass

import cv2
import numpy as np

from .imaging import composite_linear_srgb


PLACEMENT_ATTEMPTS = 20
NEUTRALS = ((225, 225, 220), (150, 152, 155), (70, 72, 76), (165, 120, 78), (205, 170, 120))
SIGNALS = ((190, 40, 35), (215, 110, 30), (35, 120, 70), (225, 195, 40), (35, 75, 160), (60, 140, 190))


@dataclass(frozen=True)
class SceneDistractor:
    """Ordered convex or star-shaped polygons in scene coordinates, painted back to front."""
    kind: str
    center: tuple[float, float]
    radius: float
    shapes: tuple[tuple[tuple[tuple[float, float], ...], tuple[int, int, int]], ...]
    shade: tuple[float, float]

    def geometry(self):
        return {'kind': self.kind, 'center': self.center, 'radius': self.radius,
                'shapes': [points for points, _ in self.shapes]}

    def evidence(self):
        return {'kind': self.kind, 'center': self.center, 'radius': self.radius,
                'colors': [color for _, color in self.shapes], 'shade': self.shade}


def _rectangle(cx, cy, half_w, half_h):
    return np.array([[cx-half_w, cy-half_h], [cx+half_w, cy-half_h], [cx+half_w, cy+half_h], [cx-half_w, cy+half_h]])


def _ellipse(half_w, half_h):
    phase = np.arange(40)*2*np.pi/40
    return np.stack((np.cos(phase)*half_w, np.sin(phase)*half_h), axis=1)


def _color(rng, palette):
    return tuple(int(v) for v in np.clip(np.array(palette[int(rng.integers(len(palette)))])+rng.integers(-18, 19, 3), 0, 255))


def _object_shapes(kind, half_w, half_h, rng):
    """Return local shapes. No kind combines a border, a circle and a cross, as the pads do."""
    signal, other = _color(rng, SIGNALS), _color(rng, NEUTRALS)
    if kind == 'sign':
        inset = float(rng.uniform(.06, .16))*min(half_w, half_h)
        shapes = [(_rectangle(0, 0, half_w, half_h), other), (_rectangle(0, 0, half_w-inset, half_h-inset), signal)]
        for row in range(int(rng.integers(1, 4))):
            y = half_h*(-.55+.45*row)
            length = float(rng.uniform(.3, .75))*half_w
            shapes.append((_rectangle(-half_w*.75+length, y, length, half_h*.09), other))
        return shapes
    if kind == 'box':
        base = _color(rng, NEUTRALS+SIGNALS)
        tape = tuple(int(v) for v in np.clip(np.array(base)*.75+45, 0, 255))
        shapes = [(_rectangle(0, 0, half_w, half_h), base), (_rectangle(0, 0, half_w, half_h*.1), tape)]
        if rng.random() < .5:
            shapes.append((_rectangle(half_w*.5, half_h*.55, half_w*.3, half_h*.22), _color(rng, NEUTRALS)))
        return shapes
    if kind == 'lid':
        return [(_ellipse(half_w, half_h), signal), (_ellipse(half_w*.8, half_h*.8), _color(rng, NEUTRALS+SIGNALS))]
    if kind == 'marking':
        return [(_rectangle(0, 0, half_w, half_h*.22), _color(rng, SIGNALS+NEUTRALS[:1]))]
    raise ValueError(f'Unknown distractor kind: {kind}')


def sample_distractors(config, camera_rect, targets, rng):
    """Sample objects clear of target circles ``(x, y, radius)`` and of each other.

    Placement that cannot satisfy clearance drops the object, never the candidate.
    """
    if config is None or rng.random() >= config.probability:
        return ()
    x, y, w, h = camera_rect
    occupied, result = list(targets), []
    for _ in range(int(rng.integers(config.count[0], config.count[1]+1))):
        kind = str(rng.choice(config.kinds))
        half_w = float(rng.uniform(*config.size_fraction))*w/2
        half_h = half_w*(float(rng.uniform(.85, 1.)) if kind == 'lid' else float(rng.uniform(*config.aspect)))
        angle = float(rng.uniform(0, 2*np.pi))
        shapes = _object_shapes(kind, half_w, half_h, rng)
        shade = (float(rng.uniform(0, config.shade)), float(rng.uniform(0, 2*np.pi)))
        radius = float(np.hypot(half_w, half_h))
        for _attempt in range(PLACEMENT_ATTEMPTS):
            cx, cy = x+float(rng.uniform(-.05, 1.05))*w, y+float(rng.uniform(-.05, 1.05))*h
            if all(np.hypot(cx-ox, cy-oy) >= radius+other+config.clearance*w for ox, oy, other in occupied):
                break
        else:
            continue
        occupied.append((cx, cy, radius))
        rotation = np.array([[np.cos(angle), np.sin(angle)], [-np.sin(angle), np.cos(angle)]])
        result.append(SceneDistractor(kind, (cx, cy), radius, tuple(
            (tuple(tuple(float(v) for v in p) for p in points@rotation+(cx, cy)), color) for points, color in shapes), shade))
    return tuple(result)


def composite_distractors(rgb, layers, scene_to_output, *, compositing='legacy'):
    """Paint projected objects onto the ground before any target is composited."""
    height, width = rgb.shape[:2]
    result = rgb
    for layer in layers:
        projected = []
        for points, color in layer.shapes:
            quad = cv2.perspectiveTransform(np.array([points], np.float64), scene_to_output)[0]
            if not np.isfinite(quad).all() or np.max(np.abs(quad)) > 1e6:
                raise ValueError('Distractor projection lies outside supported raster range')
            projected.append((quad, color))
        outline = np.concatenate([quad for quad, _ in projected])
        left, top = np.maximum(np.floor(outline.min(0)).astype(int)-1, 0)
        right, bottom = np.minimum(np.ceil(outline.max(0)).astype(int)+2, (width, height))
        if left >= right or top >= bottom:
            continue
        if result is rgb:
            result = rgb.copy()
        region = result[top:bottom, left:right]
        strength, angle = layer.shade
        ys, xs = np.mgrid[top:bottom, left:right].astype(np.float32)
        along = (xs-outline[:, 0].mean())*np.cos(angle)+(ys-outline[:, 1].mean())*np.sin(angle)
        gain = 1+strength*along/max(1., float(np.ptp(outline, axis=0).max())/2)
        for quad, color in projected:
            mask = np.zeros(region.shape[:2], np.uint8)
            cv2.fillPoly(mask, [np.rint((quad-(left, top))*256).astype(np.int32)], 255, lineType=cv2.LINE_AA, shift=8)
            alpha = mask.astype(np.float32)/255.
            paint = np.clip(np.array(color, np.float32)*gain[:, :, None], 0, 255)
            if compositing == 'linear-srgb':
                region[:] = composite_linear_srgb(region, np.rint(paint).astype(np.uint8), alpha)
            else:
                region[:] = np.rint(region*(1-alpha[:, :, None])+paint*alpha[:, :, None]).astype(np.uint8)
    return result
