"""Anatomical, per-face geometry for moustache and chin goatee placement."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from iris.vision.coordinates import normalized_to_pixels


@dataclass(frozen=True, slots=True)
class FacialHairAnchors:
    """Curved anatomical boundaries for the two facial-hair regions."""

    moustache_top: NDArray[np.float32]
    moustache_bottom: NDArray[np.float32]
    goatee_top: NDArray[np.float32]
    goatee_bottom: NDArray[np.float32]
    moustache: NDArray[np.float32]
    goatee: NDArray[np.float32]
    mouth_outline: NDArray[np.int32]
    mouth_width: float
    nose_to_upper_lip: float
    lower_lip_to_chin: float


_MOUTH_OUTLINE_IDS = (
    61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291,
    375, 321, 405, 314, 17, 84, 181, 91, 146,
)
_NOSE_BASE_IDS = (98, 97, 2, 326, 327)
_UPPER_LIP_IDS = (185, 40, 39, 37, 0, 267, 269, 270, 409)
_LOWER_LIP_IDS = (181, 84, 17, 314, 405)
_CHIN_CONTOUR_IDS = (149, 148, 152, 377, 378)


def _projected_curve(
    curve: NDArray[np.float32],
    positions: NDArray[np.float32],
    origin: NDArray[np.float32],
    across: NDArray[np.float32],
) -> NDArray[np.float32]:
    """Interpolate/extrapolate a measured face contour along its own axis."""
    coordinates = (curve - origin) @ across
    order = np.argsort(coordinates)
    coordinates = coordinates[order]
    curve = curve[order]

    # Remove duplicate projections before interpolation.
    unique_coordinates, unique_indices = np.unique(
        coordinates, return_index=True
    )
    coordinates = unique_coordinates
    curve = curve[unique_indices]
    if len(coordinates) < 2:
        raise ValueError("facial contour does not span enough of the face")

    sampled = np.column_stack(
        (
            np.interp(positions, coordinates, curve[:, 0]),
            np.interp(positions, coordinates, curve[:, 1]),
        )
    ).astype(np.float32)

    left = positions < coordinates[0]
    right = positions > coordinates[-1]
    if np.any(left):
        slope = (curve[1] - curve[0]) / (
            coordinates[1] - coordinates[0]
        )
        sampled[left] = curve[0] + (
            positions[left] - coordinates[0]
        )[:, None] * slope
    if np.any(right):
        slope = (curve[-1] - curve[-2]) / (
            coordinates[-1] - coordinates[-2]
        )
        sampled[right] = curve[-1] + (
            positions[right] - coordinates[-1]
        )[:, None] * slope
    return sampled


def _resample_contour(
    curve: NDArray[np.float32],
    count: int,
    origin: NDArray[np.float32],
    across: NDArray[np.float32],
) -> NDArray[np.float32]:
    """Resample an ordered facial contour at evenly spaced face-relative positions."""
    projected = (curve - origin) @ across
    left = float(projected.min())
    right = float(projected.max())
    positions = np.linspace(left, right, count, dtype=np.float32)
    return _projected_curve(curve, positions, origin, across)


def estimate_facial_hair_anchors(
    landmarks: NDArray[np.floating],
    image_width: int,
    image_height: int,
) -> FacialHairAnchors:
    """Measure moustache and goatee boundaries directly from MediaPipe landmarks.

    The moustache is bounded by the measured nasal base and upper-lip contour.
    The goatee is bounded by the lower-lip contour and the actual chin outline.
    No fixed pixel offsets or mouth-width multipliers determine their height.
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

    pixels = normalized_to_pixels(
        points, image_width, image_height
    )[:, :2]
    left_corner = pixels[61]
    right_corner = pixels[291]
    mouth_axis = right_corner - left_corner
    mouth_width = float(np.linalg.norm(mouth_axis))
    if mouth_width < max(8.0, image_width * 0.025):
        raise ValueError("mouth landmarks are too close to estimate facial hair")

    across = mouth_axis / mouth_width
    down = np.asarray((-across[1], across[0]), dtype=np.float32)
    nose_base = pixels[list(_NOSE_BASE_IDS)]
    nose_center = nose_base.mean(axis=0)
    chin_tip = pixels[152]
    if float(np.dot(chin_tip - nose_center, down)) < 0:
        down *= -1.0

    # Moustache: the upper edge follows the underside of the nose; the lower
    # edge follows the actual vermilion border of the upper lip.
    upper_lip = pixels[list(_UPPER_LIP_IDS)]
    moustache_bottom = upper_lip.copy()
    moustache_positions = (moustache_bottom - nose_center) @ across
    moustache_top = _projected_curve(
        nose_base,
        moustache_positions,
        nose_center,
        across,
    )

    nose_to_upper_lip = float(
        np.dot(pixels[0] - nose_center, down)
    )
    if nose_to_upper_lip < max(2.0, image_height * 0.004):
        raise ValueError("nose base and upper lip are too close")

    # Goatee: use only the central lower-lip arc and the three central chin
    # points. The cheeks and mouth corners are deliberately excluded.
    lower_lip = pixels[list(_LOWER_LIP_IDS)]
    chin_contour = pixels[list(_CHIN_CONTOUR_IDS)]

    lower_lip_center = pixels[17]
    chin_center = pixels[152]
    lower_lip_to_chin = float(
        np.dot(chin_center - lower_lip_center, down)
    )
    if lower_lip_to_chin < max(3.0, image_height * 0.006):
        raise ValueError("lower lip and chin are too close")

    # Start the goatee just below the lower lip. Flatten its top contour
    # slightly so the texture does not leave a deep central notch beneath
    # the curved lip, while preserving the face's measured orientation.
    lip_relative = lower_lip - lower_lip_center
    lateral = (lip_relative @ across)[:, None]
    vertical = (lip_relative @ down) * 0.35 + lower_lip_to_chin * 0.06
    goatee_top = (
        lower_lip_center
        + lateral * across[None, :]
        + vertical[:, None] * down[None, :]
    ).astype(np.float32)

    # The reference goatee continues slightly below the anatomical chin.
    # Extend it using the measured lower-lip-to-chin distance; the center
    # grows farther than the lateral edges to preserve a rounded silhouette.
    extension_weights = np.asarray((0.20, 0.78, 1.0, 0.78, 0.20), dtype=np.float32)
    goatee_bottom = chin_contour + (
        down[None, :]
        * (lower_lip_to_chin * 0.40)
        * extension_weights[:, None]
    )

    # The patch itself is the region between the measured curves.
    moustache = np.vstack((moustache_top, moustache_bottom[::-1])).astype(
        np.float32
    )
    goatee = np.vstack((goatee_top, goatee_bottom[::-1])).astype(np.float32)
    mouth_outline = np.rint(
        pixels[list(_MOUTH_OUTLINE_IDS)]
    ).astype(np.int32)

    return FacialHairAnchors(
        moustache_top=moustache_top,
        moustache_bottom=moustache_bottom,
        goatee_top=goatee_top,
        goatee_bottom=goatee_bottom,
        moustache=moustache,
        goatee=goatee,
        mouth_outline=mouth_outline,
        mouth_width=mouth_width,
        nose_to_upper_lip=nose_to_upper_lip,
        lower_lip_to_chin=lower_lip_to_chin,
    )
