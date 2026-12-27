"""Cached individual hair strands for face-scale AR moustache and goatee rendering."""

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
    """Canonical shape and individual, directionally grown hair strands."""

    image: NDArray[np.uint8]
    alpha: NDArray[np.uint8]
    mask: NDArray[np.uint8]
    strands: NDArray[np.float32]
    strand_colors: NDArray[np.uint8]
    strand_alpha: NDArray[np.uint8]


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
    """Build stable Bezier-like hair paths, not a solid filled facial-hair sticker.

    The compositor transforms these paths into final screen pixels before
    rasterizing them. This prevents downsampling from merging source hairs
    into a flat white patch at normal webcam distances.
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

    candidate_y, candidate_x = np.where(mask > 100)
    rng = np.random.default_rng(seed + (0 if kind == "moustache" else 7919))
    center_x = (width - 1) * 0.5
    strand_count = 92 if kind == "moustache" else 138
    sample_indices = rng.integers(0, len(candidate_x), size=strand_count)
    start_x = candidate_x[sample_indices].astype(np.float32)
    start_y = candidate_y[sample_indices].astype(np.float32)

    if kind == "moustache":
        outward = np.where(start_x < center_x, -1.0, 1.0)
        end_x = start_x + outward * rng.uniform(20.0, 58.0, size=strand_count)
        end_y = start_y + rng.normal(0.0, 4.0, size=strand_count)
        control_x = (start_x + end_x) * 0.5
        control_y = (start_y + end_y) * 0.5 + rng.normal(0.0, 2.0, size=strand_count)
    else:
        end_x = start_x + rng.normal(0.0, 3.0, size=strand_count)
        end_y = start_y + rng.uniform(45.0, 122.0, size=strand_count)
        control_x = (start_x + end_x) * 0.5 + rng.normal(0.0, 1.0, size=strand_count)
        control_y = (start_y + end_y) * 0.5

    end_x = np.clip(end_x, 0, width - 1)
    end_y = np.clip(end_y, 0, height - 1)
    control_x = np.clip(control_x, 0, width - 1)
    control_y = np.clip(control_y, 0, height - 1)
    strands = np.stack(
        (
            np.column_stack((start_x, start_y)),
            np.column_stack((control_x, control_y)),
            np.column_stack((end_x, end_y)),
        ),
        axis=1,
    ).astype(np.float32)

    brightness_levels = np.asarray(
        (0.58, 0.70, 0.82, 0.92, 1.0, 1.06, 1.12, 1.18),
        dtype=np.float32,
    )
    brightness = rng.choice(brightness_levels, size=strand_count)
    strand_colors = np.clip(
        np.asarray(color, dtype=np.float32)[None, :] * brightness[:, None],
        0,
        255,
    ).astype(np.uint8)
    strand_alpha = rng.integers(185, 246, size=strand_count, dtype=np.uint8)

    # Keep the canonical maps useful for inspection and tests. They contain
    # hair strokes only; the live compositor uses the vector paths above.
    for path, strand_color, opacity in zip(strands, strand_colors, strand_alpha):
        points = np.rint(path).astype(np.int32)
        cv2.polylines(
            image, [points], False,
            tuple(int(value) for value in strand_color),
            thickness=1, lineType=cv2.LINE_AA,
        )
        cv2.polylines(
            alpha, [points], False, int(opacity),
            thickness=1, lineType=cv2.LINE_AA,
        )

    alpha[mask == 0] = 0
    return FacialHairTexture(
        image=image,
        alpha=alpha,
        mask=mask,
        strands=strands,
        strand_colors=strand_colors,
        strand_alpha=strand_alpha,
    )
