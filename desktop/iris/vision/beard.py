"""Face-metric compositor for reference-derived moustache and goatee textures."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.facial_hair_geometry import (
    FacialHairAnchors,
    estimate_facial_hair_anchors,
)
from iris.vision.facial_hair_texture import canonical_facial_hair_texture


@dataclass(frozen=True, slots=True)
class BeardStyle:
    """Appearance controls; all placement comes from the detected face."""

    opacity: float = 0.98
    mouth_clearance: float = 1.0
    edge_softness: float = 0.18
    texture_strength: float = 1.0


def _validate_style(style: BeardStyle) -> None:
    if not 0.0 <= style.opacity <= 1.0:
        raise ValueError("opacity must be between 0 and 1")
    if style.mouth_clearance < 1.0:
        raise ValueError("mouth_clearance must be at least 1")
    if style.edge_softness < 0.0:
        raise ValueError("edge_softness must not be negative")
    if not 0.0 <= style.texture_strength <= 1.0:
        raise ValueError("texture_strength must be between 0 and 1")


def _validate_frame(frame_bgr: NDArray[np.uint8]) -> None:
    if (
        not isinstance(frame_bgr, np.ndarray)
        or frame_bgr.ndim != 3
        or frame_bgr.shape[2] != 3
        or frame_bgr.size == 0
        or frame_bgr.dtype != np.uint8
    ):
        raise ValueError("frame_bgr must be a non-empty HxWx3 uint8 image")


def _validate_landmarks(
    landmarks: NDArray[np.floating],
) -> NDArray[np.float32]:
    points = np.asarray(landmarks, dtype=np.float32)
    if (
        points.ndim != 2
        or points.shape[0] < 455
        or points.shape[1] not in (2, 3)
        or not np.isfinite(points).all()
    ):
        raise ValueError("landmarks must contain at least 455 finite 2D or 3D points")
    return points


def _mouth_clear_mask(
    anchors: FacialHairAnchors,
    width: int,
    height: int,
    clearance: float,
) -> NDArray[np.uint8]:
    points = anchors.mouth_outline.astype(np.float32)
    center = points.mean(axis=0)
    expanded = np.rint(center + (points - center) * clearance).astype(np.int32)
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(mask, [expanded], 255, lineType=cv2.LINE_AA)
    return mask


def _sample_curve(
    curve: NDArray[np.float32],
    positions: NDArray[np.float32],
    origin: NDArray[np.float32],
    across: NDArray[np.float32],
) -> NDArray[np.float32]:
    """Evaluate a facial contour at arbitrary face-relative horizontal positions."""
    coordinates = (curve - origin) @ across
    order = np.argsort(coordinates)
    coordinates = coordinates[order]
    ordered_curve = curve[order]
    coordinates, unique_indices = np.unique(
        coordinates, return_index=True
    )
    ordered_curve = ordered_curve[unique_indices]
    if len(coordinates) < 2:
        raise ValueError("facial hair contour does not span enough of the face")

    flat_positions = np.asarray(positions, dtype=np.float32).reshape(-1)
    sampled_x = np.interp(
        flat_positions, coordinates, ordered_curve[:, 0]
    )
    sampled_y = np.interp(
        flat_positions, coordinates, ordered_curve[:, 1]
    )

    left = flat_positions < coordinates[0]
    right = flat_positions > coordinates[-1]
    if np.any(left):
        slope = (ordered_curve[1] - ordered_curve[0]) / (
            coordinates[1] - coordinates[0]
        )
        sampled_x[left] = ordered_curve[0, 0] + (
            flat_positions[left] - coordinates[0]
        ) * slope[0]
        sampled_y[left] = ordered_curve[0, 1] + (
            flat_positions[left] - coordinates[0]
        ) * slope[1]
    if np.any(right):
        slope = (ordered_curve[-1] - ordered_curve[-2]) / (
            coordinates[-1] - coordinates[-2]
        )
        sampled_x[right] = ordered_curve[-1, 0] + (
            flat_positions[right] - coordinates[-1]
        ) * slope[0]
        sampled_y[right] = ordered_curve[-1, 1] + (
            flat_positions[right] - coordinates[-1]
        ) * slope[1]
    return np.column_stack((sampled_x, sampled_y)).reshape(
        (*np.asarray(positions).shape, 2)
    ).astype(np.float32)


def _face_texture_maps(
    frame_shape: tuple[int, ...],
    source_shape: tuple[int, ...],
    top_curve: NDArray[np.float32],
    bottom_curve: NDArray[np.float32],
    roi: tuple[int, int, int, int],
) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.uint8]]:
    """Build remap coordinates between two measured, curved facial boundaries.

    Each column is anchored independently to the measured upper and lower
    curves. This handles face width, lip curvature, chin width, roll and
    individual philtrum/chin proportions without fixed pixel offsets.
    """
    left, top, right, bottom = roi
    roi_width = right - left
    roi_height = bottom - top
    source_height, source_width = source_shape[:2]

    boundary = np.vstack((top_curve, bottom_curve[::-1]))
    polygon_mask = np.zeros((roi_height, roi_width), dtype=np.uint8)
    local_polygon = np.rint(
        boundary - np.asarray((left, top), dtype=np.float32)
    ).astype(np.int32)
    cv2.fillPoly(
        polygon_mask, [local_polygon], 255, lineType=cv2.LINE_AA
    )

    across_vector = bottom_curve[-1] - bottom_curve[0]
    across_length = float(np.linalg.norm(across_vector))
    if across_length < 1e-4:
        raise ValueError("facial hair contour has zero horizontal span")
    across = across_vector / across_length
    down = np.asarray((-across[1], across[0]), dtype=np.float32)
    if float(np.dot(bottom_curve.mean(axis=0) - top_curve.mean(axis=0), down)) < 0:
        down *= -1.0

    origin = (top_curve.mean(axis=0) + bottom_curve.mean(axis=0)) * 0.5
    source_positions = np.concatenate(
        (
            (top_curve - origin) @ across,
            (bottom_curve - origin) @ across,
        )
    )
    source_left = float(source_positions.min())
    source_right = float(source_positions.max())
    if source_right - source_left < 4.0:
        raise ValueError("facial hair contour has insufficient horizontal span")

    grid_x, grid_y = np.meshgrid(
        np.arange(left, right, dtype=np.float32),
        np.arange(top, bottom, dtype=np.float32),
    )
    frame_points = np.stack((grid_x, grid_y), axis=-1)
    positions = (frame_points - origin) @ across

    measured_top = _sample_curve(top_curve, positions, origin, across)
    measured_bottom = _sample_curve(bottom_curve, positions, origin, across)
    vertical_span = np.sum(
        (measured_bottom - measured_top) * down, axis=-1
    )
    safe_span = np.maximum(np.abs(vertical_span), 1e-4)
    relative_depth = np.sum(
        (frame_points - measured_top) * down, axis=-1
    ) / safe_span

    map_x = (
        (positions - source_left) / (source_right - source_left)
        * (source_width - 1)
    ).astype(np.float32)
    map_y = (
        np.clip(relative_depth, 0.0, 1.0) * (source_height - 1)
    ).astype(np.float32)

    # Only pixels between the measured curves are eligible for a hair overlay.
    polygon_mask[relative_depth < 0.0] = 0
    polygon_mask[relative_depth > 1.0] = 0
    return map_x, map_y, polygon_mask


def _composite_patch(
    frame_bgr: NDArray[np.uint8],
    kind: str,
    top_curve: NDArray[np.float32],
    bottom_curve: NDArray[np.float32],
    mouth_mask: NDArray[np.uint8],
    style: BeardStyle,
) -> NDArray[np.uint8]:
    """Remap reference hair fibres into the measured face region."""
    height, width = frame_bgr.shape[:2]
    patch = canonical_facial_hair_texture(kind)
    boundary = np.vstack((top_curve, bottom_curve[::-1]))

    left, top, roi_width, roi_height = cv2.boundingRect(boundary)
    padding = max(2, int(np.ceil(style.edge_softness * 2.0)))
    left = max(0, left - padding)
    top = max(0, top - padding)
    right = min(width, left + roi_width + padding * 2)
    bottom = min(height, top + roi_height + padding * 2)
    if right <= left or bottom <= top:
        return frame_bgr.copy()

    map_x, map_y, polygon_mask = _face_texture_maps(
        frame_bgr.shape,
        patch.alpha.shape,
        top_curve,
        bottom_curve,
        (left, top, right, bottom),
    )
    output_size = (right - left, bottom - top)
    warped_image = cv2.remap(
        patch.image,
        map_x,
        map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    warped_alpha = cv2.remap(
        patch.alpha,
        map_x,
        map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )

    mouth_roi = mouth_mask[top:bottom, left:right]
    alpha = warped_alpha.astype(np.float32) / 255.0
    alpha *= polygon_mask.astype(np.float32) / 255.0
    alpha *= 1.0 - mouth_roi.astype(np.float32) / 255.0
    alpha *= style.opacity * style.texture_strength

    if style.edge_softness > 0.0:
        alpha_u8 = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
        alpha_u8 = cv2.GaussianBlur(
            alpha_u8,
            (0, 0),
            sigmaX=style.edge_softness,
            sigmaY=style.edge_softness,
        )
        alpha = alpha_u8.astype(np.float32) / 255.0
        alpha *= polygon_mask.astype(np.float32) / 255.0
        alpha *= 1.0 - mouth_roi.astype(np.float32) / 255.0

    frame_roi = frame_bgr[top:bottom, left:right].astype(np.float32)
    alpha_3d = alpha[..., None]
    composited = (
        frame_roi * (1.0 - alpha_3d)
        + warped_image.astype(np.float32) * alpha_3d
    )
    output = frame_bgr.copy()
    output[top:bottom, left:right] = np.clip(
        composited, 0, 255
    ).astype(np.uint8)
    return output


def _prepare(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    style: BeardStyle,
) -> tuple[FacialHairAnchors, NDArray[np.uint8]] | None:
    _validate_frame(frame_bgr)
    _validate_style(style)
    points = _validate_landmarks(landmarks)
    height, width = frame_bgr.shape[:2]

    try:
        anchors = estimate_facial_hair_anchors(points, width, height)
    except ValueError as exc:
        if (
            "too close" in str(exc)
            or "insufficient" in str(exc)
            or "zero width" in str(exc)
            or "does not span enough" in str(exc)
        ):
            return None
        raise

    mouth_mask = _mouth_clear_mask(
        anchors, width, height, style.mouth_clearance
    )
    return anchors, mouth_mask


def draw_moustache(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Add the reference moustache between the measured nose and upper lip."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    anchors, mouth_mask = prepared
    return _composite_patch(
        frame_bgr,
        "moustache",
        anchors.moustache_top,
        anchors.moustache_bottom,
        mouth_mask,
        style,
    )


def draw_goatee(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Add the reference goatee between the lower lip and measured chin."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    anchors, mouth_mask = prepared
    return _composite_patch(
        frame_bgr,
        "goatee",
        anchors.goatee_top,
        anchors.goatee_bottom,
        mouth_mask,
        style,
    )


def draw_beard(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Render reference-based moustache and goatee as independent face patches."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    anchors, mouth_mask = prepared

    moustache_frame = _composite_patch(
        frame_bgr,
        "moustache",
        anchors.moustache_top,
        anchors.moustache_bottom,
        mouth_mask,
        style,
    )
    return _composite_patch(
        moustache_frame,
        "goatee",
        anchors.goatee_top,
        anchors.goatee_bottom,
        mouth_mask,
        style,
    )
