"""Landmark-warped, textured beard rendering for the live camera feed."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.coordinates import normalized_to_pixels


_BEARD_OUTLINE = (
    234, 93, 132, 58, 172, 136, 150, 149, 176, 148, 152,
    377, 400, 378, 379, 365, 397, 288, 361, 323, 454,
    291, 409, 270, 269, 267, 0, 37, 39, 40, 185, 61,
)
_MOUTH_OUTLINE = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291)
_MOUSTACHE_OUTLINE = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291)

# A two-row face mesh: upper cheek/lip contour and lower jaw contour.
# Coordinates are a neutral-face template; the matching live landmarks deform
# every triangle independently, rather than stretching one large beard sticker.
_BEARD_TOP_IDS = (234, 93, 61, 291, 454)
_BEARD_BOTTOM_IDS = (132, 136, 152, 365, 323)
_BEARD_TOP_TEMPLATE = np.asarray(
    (
        (0.18, 0.52), (0.22, 0.61), (0.40, 0.67),
        (0.60, 0.67), (0.82, 0.52),
    ),
    dtype=np.float32,
)
_BEARD_BOTTOM_TEMPLATE = np.asarray(
    (
        (0.27, 0.69), (0.41, 0.82), (0.50, 0.92),
        (0.59, 0.82), (0.78, 0.61),
    ),
    dtype=np.float32,
)
_TEXTURE_SIZE = 512


@dataclass(frozen=True, slots=True)
class BeardStyle:
    """Visual controls for a natural short beard and moustache."""

    color: tuple[int, int, int] = (35, 27, 23)
    opacity: float = 0.18
    mouth_clearance: float = 1.18
    edge_softness: float = 1.4
    texture_strength: float = 0.82
    texture_seed: int = 2026


def _validate_style(style: BeardStyle) -> None:
    if (
        not isinstance(style.color, tuple)
        or len(style.color) != 3
        or any(
            not isinstance(channel, int) or not 0 <= channel <= 255
            for channel in style.color
        )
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


def _template_mesh_points() -> NDArray[np.float32]:
    points = np.vstack((_BEARD_TOP_TEMPLATE, _BEARD_BOTTOM_TEMPLATE)).copy()
    points[:, 0] = (points[:, 0] - 0.18) / (0.82 - 0.18) * (_TEXTURE_SIZE - 1)
    points[:, 1] = (points[:, 1] - 0.52) / (0.92 - 0.52) * (_TEXTURE_SIZE - 1)
    return points.astype(np.float32)


@lru_cache(maxsize=16)
def _canonical_beard_texture(
    color: tuple[int, int, int],
    opacity: float,
    seed: int,
) -> tuple[NDArray[np.uint8], NDArray[np.uint8]]:
    """Create a stable beard texture once; the live mesh warps it per frame."""
    canvas = np.zeros((_TEXTURE_SIZE, _TEXTURE_SIZE, 3), dtype=np.uint8)
    alpha = np.zeros((_TEXTURE_SIZE, _TEXTURE_SIZE), dtype=np.uint8)

    template_points = _template_mesh_points()
    top = template_points[: len(_BEARD_TOP_IDS)]
    bottom = template_points[len(_BEARD_TOP_IDS) :]
    polygon = np.vstack((top, bottom[::-1]))
    polygon_i = np.rint(polygon).astype(np.int32)
    beard_mask = np.zeros_like(alpha)
    cv2.fillPoly(beard_mask, [polygon_i], 255, lineType=cv2.LINE_AA)
    cv2.fillPoly(canvas, [polygon_i], color, lineType=cv2.LINE_AA)
    cv2.fillPoly(
        alpha, [polygon_i], int(round(opacity * 255)), lineType=cv2.LINE_AA
    )

    rng = np.random.default_rng(seed)
    base = np.asarray(color, dtype=np.float32)
    ys, xs = np.where(beard_mask > 100)
    if len(xs) == 0:
        return canvas, alpha
    left, right = int(xs.min()), int(xs.max())
    top_y, bottom_y = int(ys.min()), int(ys.max())
    center_x = (left + right) * 0.5
    region_area = max(1, (right - left) * (bottom_y - top_y))
    strand_count = int(np.clip(region_area * 0.010, 1300, 3000))

    accepted = 0
    attempts = 0
    while accepted < strand_count and attempts < strand_count * 4:
        attempts += 1
        x = int(rng.integers(left, right + 1))
        y = int(rng.integers(top_y, bottom_y + 1))
        if beard_mask[y, x] < 100:
            continue

        length = float(rng.uniform(7.0, 19.0))
        inward = (center_x - x) * 0.018
        dx = inward + float(rng.normal(0.0, 0.75))
        dy = length
        end = (
            int(np.clip(round(x + dx), 0, _TEXTURE_SIZE - 1)),
            int(np.clip(round(y + dy), 0, _TEXTURE_SIZE - 1)),
        )
        mid = (
            int(np.clip(round(x + dx * 0.52 + rng.uniform(-0.5, 0.5)), 0, _TEXTURE_SIZE - 1)),
            int(np.clip(round(y + dy * 0.52), 0, _TEXTURE_SIZE - 1)),
        )
        path = np.asarray(((x, y), mid, end), dtype=np.int32)
        if beard_mask[end[1], end[0]] < 70:
            continue

        brightness = float(
            rng.choice((0.36, 0.48, 0.62, 0.76, 0.90, 1.05, 1.20, 1.36))
        )
        strand_color = np.clip(base * brightness, 0, 255).astype(np.uint8)
        cv2.polylines(
            canvas, [path], False,
            tuple(int(v) for v in strand_color),
            thickness=1, lineType=cv2.LINE_AA,
        )
        cv2.polylines(
            alpha, [path], False, int(rng.integers(145, 226)),
            thickness=1, lineType=cv2.LINE_AA,
        )
        accepted += 1

    return canvas, alpha


def _warp_beard_mesh(
    source_texture: NDArray[np.uint8],
    source_alpha: NDArray[np.uint8],
    target_points: NDArray[np.float32],
    width: int,
    height: int,
) -> tuple[NDArray[np.uint8], NDArray[np.uint8]]:
    """Piecewise-affine warp across the cheek-to-jaw mesh."""
    source_points = _template_mesh_points()
    warped_texture = np.zeros((height, width, 3), dtype=np.uint8)
    warped_alpha = np.zeros((height, width), dtype=np.uint8)

    column_count = len(_BEARD_TOP_IDS)
    for column in range(column_count - 1):
        top_left = column
        top_right = column + 1
        bottom_left = column_count + column
        bottom_right = column_count + column + 1
        for triangle_ids in (
            (top_left, top_right, bottom_left),
            (top_right, bottom_right, bottom_left),
        ):
            source_triangle = source_points[list(triangle_ids)]
            target_triangle = target_points[list(triangle_ids)]
            if abs(float(cv2.contourArea(target_triangle))) < 2.0:
                continue

            sx, sy, sw, sh = cv2.boundingRect(source_triangle)
            dx, dy, dw, dh = cv2.boundingRect(target_triangle)
            x0, y0 = max(0, dx), max(0, dy)
            x1, y1 = min(width, dx + dw), min(height, dy + dh)
            if x1 <= x0 or y1 <= y0 or sw < 2 or sh < 2:
                continue

            source_local = source_triangle - np.asarray((sx, sy), dtype=np.float32)
            target_local = target_triangle - np.asarray((x0, y0), dtype=np.float32)
            transform = cv2.getAffineTransform(source_local, target_local)
            output_size = (x1 - x0, y1 - y0)
            source_color_roi = source_texture[sy : sy + sh, sx : sx + sw]
            source_alpha_roi = source_alpha[sy : sy + sh, sx : sx + sw]
            color_roi = cv2.warpAffine(
                source_color_roi, transform, output_size,
                flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
            )
            alpha_roi = cv2.warpAffine(
                source_alpha_roi, transform, output_size,
                flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
            )

            triangle_mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
            cv2.fillConvexPoly(
                triangle_mask, np.rint(target_local).astype(np.int32),
                255, lineType=cv2.LINE_AA,
            )
            color_region = warped_texture[y0:y1, x0:x1]
            alpha_region = warped_alpha[y0:y1, x0:x1]
            inside = triangle_mask > 0
            color_region[inside] = color_roi[inside]
            alpha_region[inside] = np.maximum(
                alpha_region[inside], alpha_roi[inside]
            )

    return warped_texture, warped_alpha


def _blend_texture(
    frame: NDArray[np.uint8],
    texture: NDArray[np.uint8],
    texture_alpha: NDArray[np.uint8],
    clip_mask: NDArray[np.uint8],
    strength: float,
) -> NDArray[np.uint8]:
    points = cv2.findNonZero(clip_mask)
    if points is None:
        return frame.copy()

    x, y, width, height = cv2.boundingRect(points)
    if width <= 0 or height <= 0:
        return frame.copy()

    frame_roi = frame[y : y + height, x : x + width]
    texture_roi = texture[y : y + height, x : x + width]
    alpha_roi = texture_alpha[y : y + height, x : x + width]
    clip_roi = clip_mask[y : y + height, x : x + width]
    effective_alpha = (
        alpha_roi.astype(np.float32)
        * (clip_roi.astype(np.float32) / 255.0)
        * strength
    )[..., None] / 255.0

    output = frame.copy()
    output[y : y + height, x : x + width] = np.clip(
        frame_roi.astype(np.float32) * (1.0 - effective_alpha)
        + texture_roi.astype(np.float32) * effective_alpha,
        0,
        255,
    ).astype(np.uint8)
    return output


def _expand_polygon(
    polygon: NDArray[np.int32], factor: float
) -> NDArray[np.int32]:
    points = polygon.astype(np.float32)
    center = points.mean(axis=0)
    return np.rint(center + (points - center) * factor).astype(np.int32)


def _draw_moustache(
    frame: NDArray[np.uint8],
    pixels: NDArray[np.float32],
    mouth_mask: NDArray[np.uint8],
    cheek_distance: float,
    style: BeardStyle,
) -> NDArray[np.uint8]:
    """Render short directional hairs in a cropped upper-lip region."""
    height, width = frame.shape[:2]
    moustache = _pixel_polygon(
        pixels, _MOUSTACHE_OUTLINE, width, height
    ).astype(np.float32)
    center = moustache.mean(axis=0)
    moustache = center + (moustache - center) * 1.28

    eye_center = (pixels[33, :2] + pixels[263, :2]) * 0.5
    down = pixels[0, :2] - eye_center
    down_length = float(np.linalg.norm(down))
    if down_length > 1e-4:
        moustache -= down / down_length * cheek_distance * 0.012

    polygon = np.rint(moustache).astype(np.int32)
    left, top, roi_width, roi_height = cv2.boundingRect(polygon)
    left = max(0, left - 2)
    top = max(0, top - 2)
    right = min(width, left + roi_width + 4)
    bottom = min(height, top + roi_height + 4)
    if right <= left or bottom <= top:
        return frame

    polygon_local = polygon - np.asarray((left, top), dtype=np.int32)
    roi_shape = (bottom - top, right - left)
    moustache_mask = np.zeros(roi_shape, dtype=np.uint8)
    cv2.fillPoly(
        moustache_mask, [polygon_local], 255, lineType=cv2.LINE_AA
    )
    mouth_roi = mouth_mask[top:bottom, left:right]
    moustache_mask[mouth_roi > 0] = 0

    ys, xs = np.where(moustache_mask > 100)
    if len(xs) < 8:
        return frame

    x_min, x_max = int(xs.min()), int(xs.max())
    y_min, y_max = int(ys.min()), int(ys.max())
    center_x = float((x_min + x_max) * 0.5)
    roi_width = max(1, x_max - x_min)
    rng = np.random.default_rng(style.texture_seed + 17)
    stroke_count = min(105, max(36, int(roi_width * 0.40)))
    texture = np.zeros((*roi_shape, 3), dtype=np.uint8)
    stroke_alpha = np.zeros(roi_shape, dtype=np.uint8)
    base = np.asarray(style.color, dtype=np.float32)

    accepted = 0
    attempts = 0
    while accepted < stroke_count and attempts < stroke_count * 4:
        attempts += 1
        x = int(rng.integers(x_min, x_max + 1))
        y = int(rng.integers(y_min, y_max + 1))
        if moustache_mask[y, x] < 100:
            continue

        length = float(rng.uniform(1.5, max(3.0, cheek_distance * 0.012)))
        outward = 1.0 if x >= center_x else -1.0
        end_x = round(x + outward * length * rng.uniform(0.25, 0.55))
        end_y = round(y + rng.uniform(-1.5, 1.8))
        end_x = max(0, min(right - left - 1, end_x))
        end_y = max(0, min(bottom - top - 1, end_y))
        factor = float(rng.choice((0.38, 0.55, 0.72, 0.92, 1.15, 1.32)))
        hair_color = tuple(
            int(min(255.0, max(0.0, float(channel) * factor)))
            for channel in base
        )
        cv2.line(
            texture, (x, y), (end_x, end_y),
            hair_color, 1, lineType=cv2.LINE_AA,
        )
        cv2.line(
            stroke_alpha, (x, y), (end_x, end_y), 190, 1,
            lineType=cv2.LINE_AA,
        )
        accepted += 1

    feathered = cv2.GaussianBlur(moustache_mask, (0, 0), sigmaX=0.7)
    feathered[mouth_roi > 0] = 0
    frame_roi = frame[top:bottom, left:right].astype(np.float32)
    base_alpha = (
        feathered.astype(np.float32) / 255.0 * style.opacity * 0.62
    )[..., None]
    base_color = np.asarray(style.color, dtype=np.float32)[None, None, :]
    blended = frame_roi * (1.0 - base_alpha) + base_color * base_alpha

    hair_alpha = (
        stroke_alpha.astype(np.float32) / 255.0
        * feathered.astype(np.float32) / 255.0
        * style.texture_strength
    )[..., None]
    blended = (
        blended * (1.0 - hair_alpha)
        + texture.astype(np.float32) * hair_alpha
    )
    output = frame.copy()
    output[top:bottom, left:right] = np.clip(
        blended, 0, 255
    ).astype(np.uint8)
    return output


def draw_beard(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Warp a short-beard texture over a face mesh and preserve the mouth.

    MediaPipe cheek, upper-lip and jaw landmarks form a small 2D mesh. Each
    triangle is warped independently, so the beard follows the changing jaw
    contour instead of becoming a fixed dark polygon when the head turns.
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
    cheek_distance = float(
        np.linalg.norm(pixels[454, :2] - pixels[234, :2])
    )
    if cheek_distance < max(12.0, width * 0.035):
        return frame_bgr.copy()

    jaw_polygon = _pixel_polygon(
        pixels, _BEARD_OUTLINE, width, height
    )
    jaw_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(jaw_mask, [jaw_polygon], 255, lineType=cv2.LINE_AA)

    mouth_polygon = _pixel_polygon(
        pixels, _MOUTH_OUTLINE, width, height
    )
    mouth_polygon = _expand_polygon(mouth_polygon, style.mouth_clearance)
    mouth_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(mouth_mask, [mouth_polygon], 255, lineType=cv2.LINE_AA)

    source_texture, source_alpha = _canonical_beard_texture(
        style.color, style.opacity, style.texture_seed
    )
    target_ids = (*_BEARD_TOP_IDS, *_BEARD_BOTTOM_IDS)
    target_points = pixels[list(target_ids), :2].astype(np.float32)
    warped_texture, warped_alpha = _warp_beard_mesh(
        source_texture, source_alpha, target_points, width, height
    )

    clip_mask = jaw_mask
    if style.edge_softness:
        clip_mask = cv2.GaussianBlur(
            jaw_mask, (0, 0), sigmaX=style.edge_softness,
            sigmaY=style.edge_softness,
        )
    clip_mask[mouth_mask > 0] = 0

    output = _blend_texture(
        frame_bgr, warped_texture, warped_alpha,
        clip_mask, style.texture_strength,
    )
    return _draw_moustache(
        output, pixels, mouth_mask, cheek_distance, style
    )
