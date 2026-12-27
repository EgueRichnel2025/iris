"""Face-anchored beard rendering from MediaPipe face landmarks."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.coordinates import normalized_to_pixels


# Face oval points, from one cheek, along the jaw and chin, to the other cheek.
_BEARD_OUTLINE = (
    234, 93, 132, 58, 172, 136, 150, 149, 176, 148, 152,
    377, 400, 378, 379, 365, 397, 288, 361, 323, 454,
)
# Outer lip contour leaves the mouth visible while the beard follows the jaw.
_MOUTH_OUTLINE = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291)
# Upper-lip contour used for a small moustache patch.
_MOUSTACHE_OUTLINE = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291)


@dataclass(frozen=True, slots=True)
class BeardStyle:
    """Appearance controls for a natural-looking dark beard overlay."""

    color: tuple[int, int, int] = (38, 32, 30)
    opacity: float = 0.78
    mouth_clearance: float = 1.24
    edge_softness: float = 1.7
    texture_strength: float = 0.20


def _validate_style(style: BeardStyle) -> None:
    if (
        not isinstance(style.color, tuple)
        or len(style.color) != 3
        or any(not isinstance(channel, int) or not 0 <= channel <= 255 for channel in style.color)
    ):
        raise ValueError("color must be a BGR tuple with channels from 0 to 255")
    if not 0.0 <= style.opacity <= 1.0:
        raise ValueError("opacity must be between 0 and 1")
    if style.mouth_clearance < 1.0:
        raise ValueError("mouth_clearance must be at least 1")
    if style.edge_softness < 0.0:
        raise ValueError("edge_softness must not be negative")
    if not 0.0 <= style.texture_strength <= 1.0:
        raise ValueError("texture_strength must be between 0 and 1")


def _pixel_polygon(
    pixels: NDArray[np.float32],
    indices: tuple[int, ...],
    width: int,
    height: int,
) -> NDArray[np.int32]:
    points = pixels[list(indices), :2].copy()
    points[:, 0] = np.clip(points[:, 0], 0, width - 1)
    points[:, 1] = np.clip(points[:, 1], 0, height - 1)
    return np.rint(points).astype(np.int32)


def draw_beard(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Add a softly blended beard and moustache without changing the source frame.

    Landmarks are normalized MediaPipe coordinates. The jaw contour anchors the
    beard to the lower face, and a separate mouth mask preserves lip movement.
    """
    _validate_style(style)
    if (
        not isinstance(frame_bgr, np.ndarray)
        or frame_bgr.ndim != 3
        or frame_bgr.shape[2] != 3
        or frame_bgr.size == 0
        or frame_bgr.dtype != np.uint8
    ):
        raise ValueError("frame_bgr must be a non-empty HxWx3 uint8 image")

    points = np.asarray(landmarks, dtype=np.float32)
    if (
        points.ndim != 2
        or points.shape[0] < 455
        or points.shape[1] not in (2, 3)
        or not np.isfinite(points).all()
    ):
        raise ValueError("landmarks must contain at least 455 finite 2D or 3D points")

    height, width = frame_bgr.shape[:2]
    pixels = normalized_to_pixels(points, width, height)
    cheek_distance = float(np.linalg.norm(pixels[454, :2] - pixels[234, :2]))
    if cheek_distance < max(12.0, width * 0.035):
        return frame_bgr.copy()

    beard_mask = np.zeros((height, width), dtype=np.uint8)
    jaw = _pixel_polygon(pixels, _BEARD_OUTLINE, width, height)
    cv2.fillPoly(beard_mask, [jaw], 255, lineType=cv2.LINE_AA)

    # Keep the lips clear even when the user's mouth is open or moving.
    mouth = _pixel_polygon(pixels, _MOUTH_OUTLINE, width, height).astype(np.float32)
    center = mouth.mean(axis=0)
    mouth = np.rint(center + (mouth - center) * style.mouth_clearance).astype(np.int32)
    cv2.fillPoly(beard_mask, [mouth], 0, lineType=cv2.LINE_AA)

    # Add a subtle moustache that follows the upper lip instead of a fixed sprite.
    moustache_mask = np.zeros_like(beard_mask)
    moustache = _pixel_polygon(pixels, _MOUSTACHE_OUTLINE, width, height).astype(np.float32)
    moustache[:, 1] -= height * 0.009
    cv2.fillPoly(
        moustache_mask,
        [np.rint(moustache).astype(np.int32)],
        255,
        lineType=cv2.LINE_AA,
    )
    combined_mask = cv2.max(beard_mask, moustache_mask)

    if style.edge_softness:
        sigma = style.edge_softness
        combined_mask = cv2.GaussianBlur(
            combined_mask, (0, 0), sigmaX=sigma, sigmaY=sigma
        )
        # Feather the beard edge, but never let that blur tint the lips again.
        cv2.fillPoly(combined_mask, [mouth], 0, lineType=cv2.LINE_8)

    # A restrained vertical color variation avoids a flat, sticker-like patch.
    vertical = np.linspace(0.91, 1.08, height, dtype=np.float32)[:, None, None]
    beard_color = np.asarray(style.color, dtype=np.float32)[None, None, :]
    tint = np.clip(beard_color * vertical, 0, 255)
    alpha = (combined_mask.astype(np.float32) / 255.0 * style.opacity)[..., None]
    output = (
        frame_bgr.astype(np.float32) * (1.0 - alpha) + tint * alpha
    ).clip(0, 255).astype(np.uint8)

    # Sparse, short strokes add a little hair texture without obscuring the face.
    if style.texture_strength:
        x_values = jaw[:, 0]
        y_values = jaw[:, 1]
        left = max(0, int(x_values.min()))
        right = min(width - 1, int(x_values.max()))
        top = max(0, int(y_values.min()))
        bottom = min(height - 1, int(y_values.max()))
        region_area = max(0, right - left) * max(0, bottom - top)
        stroke_count = min(260, max(35, region_area // 420))
        seed = (left * 73856093) ^ (top * 19349663) ^ (right * 83492791) ^ bottom
        rng = np.random.default_rng(seed)
        texture = np.zeros_like(frame_bgr)
        for _ in range(stroke_count):
            x = int(rng.integers(left, max(left + 1, right + 1)))
            y = int(rng.integers(top, max(top + 1, bottom + 1)))
            if combined_mask[y, x] < 80:
                continue
            length = int(rng.integers(2, 5))
            end = (int(np.clip(x + rng.integers(-2, 3), 0, width - 1)),
                   int(np.clip(y + length, 0, height - 1)))
            if rng.random() < 0.5:
                stroke_color = (58, 51, 47)
            else:
                stroke_color = (19, 18, 18)
            cv2.line(texture, (x, y), end, stroke_color, 1, cv2.LINE_AA)
        texture_alpha = (
            combined_mask.astype(np.float32) / 255.0 * style.texture_strength
        )[..., None]
        output = (
            output.astype(np.float32) * (1.0 - texture_alpha)
            + texture.astype(np.float32) * texture_alpha
        ).clip(0, 255).astype(np.uint8)

    return output
