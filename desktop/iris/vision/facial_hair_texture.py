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
        (58, 8), (198, 8), (230, 38), (248, 85), (248, 145),
        (235, 205), (210, 255), (180, 285), (128, 306),
        (76, 285), (46, 255), (21, 205), (8, 145),
        (8, 85), (26, 38),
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

    candidate_y, candidate_x = np.where(mask > 100)
    rng = np.random.default_rng(seed + (0 if kind == "moustache" else 7919))
    base = np.asarray(color, dtype=np.float32)
    center_x = (width - 1) * 0.5
    strand_count = 1650 if kind == "moustache" else 2450

    # Sample valid seed points in one vectorized operation. The former Python
    # loop issued thousands of individual OpenCV calls on the first filter frame.
    sample_indices = rng.integers(0, len(candidate_x), size=strand_count)
    start_x = candidate_x[sample_indices].astype(np.float32)
    start_y = candidate_y[sample_indices].astype(np.float32)

    if kind == "moustache":
        direction = np.where(start_x < center_x, -1.0, 1.0)
        dx = direction * rng.uniform(4.0, 14.0, size=strand_count)
        dy = rng.normal(0.2, 2.0, size=strand_count)
        mid_dx = dx * 0.52
        mid_dy = dy * 0.52 + rng.normal(0.0, 1.0, size=strand_count)
    else:
        dx = rng.normal(0.0, 2.2, size=strand_count)
        dy = rng.uniform(5.0, 17.0, size=strand_count)
        mid_dx = dx * 0.52 + rng.normal(0.0, 0.8, size=strand_count)
        mid_dy = dy * 0.52

    end_x = np.clip(start_x + dx, 0, width - 1)
    end_y = np.clip(start_y + dy, 0, height - 1)
    middle_x = np.clip(start_x + mid_dx, 0, width - 1)
    middle_y = np.clip(start_y + mid_dy, 0, height - 1)

    # Rasterize each curved strand with vectorized quadratic Bezier samples.
    t = np.linspace(0.0, 1.0, 13, dtype=np.float32)[None, :]
    one_minus_t = 1.0 - t
    line_x = (
        one_minus_t**2 * start_x[:, None]
        + 2.0 * one_minus_t * t * middle_x[:, None]
        + t**2 * end_x[:, None]
    )
    line_y = (
        one_minus_t**2 * start_y[:, None]
        + 2.0 * one_minus_t * t * middle_y[:, None]
        + t**2 * end_y[:, None]
    )
    line_x = np.clip(np.rint(line_x), 0, width - 1).astype(np.int32)
    line_y = np.clip(np.rint(line_y), 0, height - 1).astype(np.int32)

    brightness_choices = np.asarray(
        (0.62, 0.72, 0.82, 0.91, 1.0, 1.06, 1.12, 1.18),
        dtype=np.float32,
    )
    brightness = rng.choice(brightness_choices, size=strand_count)
    strand_colors = np.clip(
        base[None, :] * brightness[:, None], 0, 255
    ).astype(np.uint8)
    strand_alpha = rng.integers(170, 246, size=strand_count, dtype=np.uint8)

    image[line_y, line_x] = strand_colors[:, None, :]
    alpha[line_y, line_x] = strand_alpha[:, None]

    # A minority of thicker hairs adds soft volume without making a solid mask.
    thick = rng.random(strand_count) < 0.12
    if kind == "moustache":
        thick_x = line_x[thick]
        thick_y = np.clip(line_y[thick] + 1, 0, height - 1)
    else:
        thick_x = np.clip(line_x[thick] + 1, 0, width - 1)
        thick_y = line_y[thick]
    image[thick_y, thick_x] = strand_colors[thick, None, :]
    alpha[thick_y, thick_x] = strand_alpha[thick, None]

    # A very light feather keeps the silhouette from reading as a hard sticker.
    alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=0.32, sigmaY=0.32)
    return FacialHairTexture(image=image, alpha=alpha, mask=mask)
