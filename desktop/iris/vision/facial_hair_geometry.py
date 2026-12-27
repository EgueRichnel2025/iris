"""Geometric anchors for a separate moustache and chin goatee."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from iris.vision.coordinates import normalized_to_pixels


@dataclass(frozen=True, slots=True)
class FacialHairAnchors:
    """Face-relative quadrilaterals for the two independent hair patches."""

    moustache: NDArray[np.float32]
    goatee: NDArray[np.float32]
    mouth_outline: NDArray[np.int32]
    mouth_width: float


_MOUTH_OUTLINE_IDS = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291)


def estimate_facial_hair_anchors(
    landmarks: NDArray[np.floating],
    image_width: int,
    image_height: int,
    *,
    moustache_height_factor: float = 0.18,
    goatee_width_factor: float = 0.76,
    goatee_length_factor: float = 0.88,
) -> FacialHairAnchors:
    """Compute a lip-aligned moustache and a compact chin-only goatee.

    The moustache is placed above the upper lip. The goatee starts just below
    the lower lip and tapers towards the chin tip; neither patch follows the
    cheek or full jaw contour.
    """
    points = np.asarray(landmarks, dtype=np.float32)
    if (
        points.ndim != 2
        or points.shape[0] < 455
        or points.shape[1] not in (2, 3)
        or not np.isfinite(points).all()
    ):
        raise ValueError("landmarks must contain at least 455 finite 2D or 3D points")
    if image_width < 2 or image_height < 2:
        raise ValueError("image dimensions must both be at least 2")
    if moustache_height_factor <= 0:
        raise ValueError("moustache_height_factor must be positive")
    if not 0 < goatee_width_factor <= 1.5:
        raise ValueError("goatee_width_factor must be in (0, 1.5]")
    if not 0 < goatee_length_factor <= 1.25:
        raise ValueError("goatee_length_factor must be in (0, 1.25]")

    pixels = normalized_to_pixels(points, image_width, image_height)[:, :2]
    left_corner = pixels[61].copy()
    right_corner = pixels[291].copy()
    mouth_axis = right_corner - left_corner
    mouth_width = float(np.linalg.norm(mouth_axis))
    if mouth_width < max(8.0, image_width * 0.025):
        raise ValueError("mouth landmarks are too close to estimate facial hair")

    across = mouth_axis / mouth_width
    lower_lip_center = np.asarray(
        ((left_corner[0] + right_corner[0]) * 0.5, pixels[17, 1]),
        dtype=np.float32,
    )
    chin_tip = pixels[152].copy()

    down = chin_tip - lower_lip_center
    down -= float(np.dot(down, across)) * across
    down_length = float(np.linalg.norm(down))
    if down_length < max(4.0, image_height * 0.015):
        raise ValueError("chin and lower-lip landmarks are too close")
    down /= down_length
    if float(np.dot(chin_tip - lower_lip_center, down)) < 0:
        down *= -1.0
    up = -down

    # The moustache sits above the vermilion border. Its lower edge follows
    # the mouth corners; the separate mouth mask protects the moving lips.
    moustache_height = mouth_width * moustache_height_factor
    tail_extension = mouth_width * 0.025
    moustache = np.asarray(
        (
            left_corner - across * tail_extension + up * moustache_height,
            right_corner + across * tail_extension + up * moustache_height,
            right_corner - down * mouth_width * 0.015,
            left_corner - down * mouth_width * 0.015,
        ),
        dtype=np.float32,
    )

    chin_distance = float(np.dot(chin_tip - lower_lip_center, down))
    goatee_height = chin_distance * goatee_length_factor
    goatee_start = lower_lip_center + down * mouth_width * 0.105
    goatee_end = lower_lip_center + down * goatee_height
    half_top_width = mouth_width * goatee_width_factor * 0.5
    half_bottom_width = mouth_width * 0.075
    goatee = np.asarray(
        (
            goatee_start - across * half_top_width,
            goatee_start + across * half_top_width,
            goatee_end + across * half_bottom_width,
            goatee_end - across * half_bottom_width,
        ),
        dtype=np.float32,
    )

    mouth_outline = np.rint(
        pixels[list(_MOUTH_OUTLINE_IDS)]
    ).astype(np.int32)
    return FacialHairAnchors(
        moustache=moustache,
        goatee=goatee,
        mouth_outline=mouth_outline,
        mouth_width=mouth_width,
    )
