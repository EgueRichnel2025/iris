"""Deterministic off-white hair textures for AR moustache and goatee patches."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import cv2
import numpy as np
from numpy.typing import NDArray


HairPatchKind = Literal["moustache", "goatee"]


@dataclass(frozen=True, slots=True)
class FacialHairTexture:
    """Canonical BGR texture and alpha map for one facial-hair style."""

    image: NDArray[np.uint8]
    alpha: NDArray[np.uint8]
    mask: NDArray[np.uint8]


_MOUSTACHE_SIZE = (384, 160)
_GOATEE_SIZE = (256, 320)

_MOUSTACHE_SHAPE = np.asarray(
    (
        (4, 92), (19, 65), (49, 43), (87, 32), (121, 39),
        (151, 55), (192, 62), (233, 55), (263, 39), (297, 32),
        (335, 43), (365, 65), (380, 92), (352, 150), (323, 142),
        (293, 126), (260, 120), (231, 132), (192, 137), (153, 132),
        (124, 120), (91, 126), (61, 142), (32, 150),
    ),
    dtype=np.int32,
)
_GOATEE_SHAPE = np.asarray(
    (
        (72, 5), (184, 5), (220, 25), (242, 67), (240, 122),
        (222, 176), (192, 230), (153, 280), (128, 312),
        (103, 280), (64, 230), (34, 176), (16, 122),
        (14, 67), (36, 25),
    ),
    dtype=np.int32,
)


@lru_cache(maxsize=16)
def canonical_facial_hair_texture(
    kind: HairPatchKind,
    color: tuple[int, int, int] = (238, 240, 242),
    seed: int = 2026,
) -> FacialHairTexture:
    """Build a stable, soft white-hair texture once per kind/color/seed.

    Moustache strands grow outward from the philtrum. Goatee strands follow
    the downward direction of the chin. The generated arrays are cached and
    treated as immutable by the compositor to avoid per-frame random flicker.
    """
    if kind not in {"moustache", "goatee"}:
        raise ValueError(f"Unknown facial hair texture kind: {kind}")
    if (
        not isinstance(color, tuple)
        or len(color) != 3
        or any(not isinstance(channel, int) or not 0 <= channel <= 255 for channel in color)
    ):
        raise ValueError("color must be a BGR tuple with channels from 0 to 255")

    width, height = _MOUSTACHE_SIZE if kind == "moustache" else _GOATEE_SIZE
    shape = _MOUSTACHE_SHAPE if kind == "moustache" else _GOATEE_SHAPE
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(mask, [shape], 255, lineType=cv2.LINE_AA)

    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:] = color
    alpha = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(alpha, [shape], 150, lineType=cv2.LINE_AA)

    ys, xs = np.where(mask > 100)
    rng = np.random.default_rng(seed + (0 if kind == "moustache" else 7919))
    base = np.asarray(color, dtype=np.float32)
    center_x = (width - 1) * 0.5
    strand_count = 1650 if kind == "moustache" else 2450
    accepted = 0
    attempts = 0

    while accepted < strand_count and attempts < strand_count * 3:
        attempts += 1
        x = int(rng.choice(xs))
        y = int(rng.choice(ys))
        if mask[y, x] < 100:
            continue

        if kind == "moustache":
            direction = -1.0 if x < center_x else 1.0
            length = float(rng.uniform(4.0, 14.0))
            dx = direction * length
            dy = float(rng.normal(0.2, 2.0))
            mid_dx = dx * 0.52
            mid_dy = dy * 0.52 + float(rng.normal(0.0, 1.0))
        else:
            length = float(rng.uniform(5.0, 17.0))
            dx = float(rng.normal(0.0, 2.2))
            dy = length
            mid_dx = dx * 0.52 + float(rng.normal(0.0, 0.8))
            mid_dy = dy * 0.52

        end = (
            int(np.clip(round(x + dx), 0, width - 1)),
            int(np.clip(round(y + dy), 0, height - 1)),
        )
        middle = (
            int(np.clip(round(x + mid_dx), 0, width - 1)),
            int(np.clip(round(y + mid_dy), 0, height - 1)),
        )
        if mask[end[1], end[0]] < 45:
            continue

        brightness = float(
            rng.choice((0.62, 0.72, 0.82, 0.91, 1.0, 1.06, 1.12, 1.18))
        )
        strand_color = tuple(
            int(min(255.0, max(0.0, float(channel) * brightness)))
            for channel in base
        )
        path = np.asarray(((x, y), middle, end), dtype=np.int32)
        thickness = 2 if rng.random() < 0.12 else 1
        cv2.polylines(
            image, [path], False, strand_color,
            thickness=thickness, lineType=cv2.LINE_AA,
        )
        cv2.polylines(
            alpha, [path], False, int(rng.integers(170, 246)),
            thickness=thickness, lineType=cv2.LINE_AA,
        )
        accepted += 1

    # A very light feather keeps the silhouette from reading as a hard sticker.
    alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=0.32, sigmaY=0.32)
    return FacialHairTexture(image=image, alpha=alpha, mask=mask)
