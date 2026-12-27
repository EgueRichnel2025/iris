"""Separate, face-tracked white moustache and chin-goatee rendering."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.coordinates import normalized_to_pixels
from iris.vision.facial_hair_geometry import (
    FacialHairAnchors,
    estimate_facial_hair_anchors,
)
from iris.vision.facial_hair_texture import canonical_facial_hair_texture


@dataclass(frozen=True, slots=True)
class BeardStyle:
    """Independent visual controls shared by the moustache and goatee."""

    color: tuple[int, int, int] = (238, 240, 242)
    opacity: float = 0.94
    mouth_clearance: float = 1.12
    edge_softness: float = 0.8
    texture_strength: float = 0.96
    texture_seed: int = 2026
    moustache_height_factor: float = 0.30
    goatee_width_factor: float = 0.58
    goatee_length_factor: float = 1.0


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
    if style.moustache_height_factor <= 0:
        raise ValueError("moustache_height_factor must be positive")
    if not 0 < style.goatee_width_factor <= 1.5:
        raise ValueError("goatee_width_factor must be in (0, 1.5]")
    if not 0 < style.goatee_length_factor <= 1.25:
        raise ValueError("goatee_length_factor must be in (0, 1.25]")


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
    if clearance > 1.0:
        mask = cv2.dilate(mask, np.ones((3, 3), dtype=np.uint8), iterations=1)
    return mask


def _composite_patch(
    frame_bgr: NDArray[np.uint8],
    kind: str,
    quad: NDArray[np.float32],
    mouth_mask: NDArray[np.uint8],
    style: BeardStyle,
) -> NDArray[np.uint8]:
    """Rasterize individual hair curves only after they reach screen scale."""
    height, width = frame_bgr.shape[:2]
    patch = canonical_facial_hair_texture(
        kind, color=style.color, seed=style.texture_seed
    )
    source_height, source_width = patch.mask.shape
    source_corners = np.asarray(
        (
            (0.0, 0.0),
            (source_width - 1.0, 0.0),
            (source_width - 1.0, source_height - 1.0),
            (0.0, source_height - 1.0),
        ),
        dtype=np.float32,
    )

    destination = np.asarray(quad, dtype=np.float32)
    left, top, roi_width, roi_height = cv2.boundingRect(destination)
    padding = max(2, int(round(style.edge_softness * 3.0)))
    left = max(0, left - padding)
    top = max(0, top - padding)
    right = min(width, left + roi_width + padding * 2)
    bottom = min(height, top + roi_height + padding * 2)
    if right <= left or bottom <= top:
        return frame_bgr.copy()

    destination_local = destination - np.asarray((left, top), dtype=np.float32)
    transform = cv2.getPerspectiveTransform(source_corners, destination_local)
    output_size = (right - left, bottom - top)

    # Transform vector hair paths, not a pre-filled bitmap. Each line is
    # rasterized at the final webcam resolution, so thin strands survive.
    screen_strands = cv2.perspectiveTransform(
        patch.strands.reshape(-1, 1, 2), transform
    ).reshape(-1, 3, 2)
    hair_image = np.zeros((output_size[1], output_size[0], 3), dtype=np.uint8)
    hair_alpha = np.zeros((output_size[1], output_size[0]), dtype=np.uint8)

    for index, (path, color, opacity) in enumerate(
        zip(screen_strands, patch.strand_colors, patch.strand_alpha)
    ):
        local_path = np.rint(path).astype(np.int32)
        color_tuple = tuple(int(channel) for channel in color)
        thickness = 2 if index % 13 == 0 else 1
        cv2.polylines(
            hair_image, [local_path], False, color_tuple,
            thickness=thickness, lineType=cv2.LINE_AA,
        )
        cv2.polylines(
            hair_alpha, [local_path], False, int(opacity),
            thickness=thickness, lineType=cv2.LINE_AA,
        )

    patch_mask = cv2.warpPerspective(
        patch.mask,
        transform,
        output_size,
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
    )
    mouth_roi = mouth_mask[top:bottom, left:right]
    visible_mask = (
        patch_mask.astype(np.float32) / 255.0
        * (1.0 - mouth_roi.astype(np.float32) / 255.0)
    )
    alpha = hair_alpha.astype(np.float32) / 255.0
    alpha *= visible_mask * style.opacity * style.texture_strength

    if style.edge_softness:
        alpha_u8 = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
        alpha_u8 = cv2.GaussianBlur(
            alpha_u8,
            (0, 0),
            sigmaX=min(0.45, style.edge_softness * 0.35),
            sigmaY=min(0.45, style.edge_softness * 0.35),
        )
        alpha = alpha_u8.astype(np.float32) / 255.0
        alpha *= 1.0 - mouth_roi.astype(np.float32) / 255.0

    frame_roi = frame_bgr[top:bottom, left:right].astype(np.float32)
    alpha_3d = alpha[..., None]
    result = (
        frame_roi * (1.0 - alpha_3d)
        + hair_image.astype(np.float32) * alpha_3d
    )
    output = frame_bgr.copy()
    output[top:bottom, left:right] = np.clip(result, 0, 255).astype(np.uint8)
    return output


def _prepare(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    style: BeardStyle,
) -> tuple[NDArray[np.float32], FacialHairAnchors, NDArray[np.uint8]] | None:
    _validate_frame(frame_bgr)
    _validate_style(style)
    points = _validate_landmarks(landmarks)

    height, width = frame_bgr.shape[:2]
    pixels = normalized_to_pixels(points, width, height)
    mouth_width = float(np.linalg.norm(pixels[291, :2] - pixels[61, :2]))
    if mouth_width < max(8.0, width * 0.025):
        return None

    chin_distance = float(np.linalg.norm(pixels[152, :2] - pixels[17, :2]))
    if chin_distance < max(4.0, height * 0.015):
        return None

    anchors = estimate_facial_hair_anchors(
        points,
        width,
        height,
        moustache_height_factor=style.moustache_height_factor,
        goatee_width_factor=style.goatee_width_factor,
        goatee_length_factor=style.goatee_length_factor,
    )
    mouth_mask = _mouth_clear_mask(
        anchors, width, height, style.mouth_clearance
    )
    return points, anchors, mouth_mask


def draw_moustache(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Add only the white moustache above the upper lip."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    _, anchors, mouth_mask = prepared
    return _composite_patch(
        frame_bgr, "moustache", anchors.moustache, mouth_mask, style
    )


def draw_goatee(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Add only the compact white goatee below the lower lip."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    _, anchors, mouth_mask = prepared
    return _composite_patch(
        frame_bgr, "goatee", anchors.goatee, mouth_mask, style
    )


def draw_beard(
    frame_bgr: NDArray[np.uint8],
    landmarks: NDArray[np.floating],
    *,
    style: BeardStyle = BeardStyle(),
) -> NDArray[np.uint8]:
    """Composite a separate moustache and chin goatee onto a camera frame."""
    prepared = _prepare(frame_bgr, landmarks, style)
    if prepared is None:
        return frame_bgr.copy()
    _, anchors, mouth_mask = prepared

    moustache_frame = _composite_patch(
        frame_bgr, "moustache", anchors.moustache, mouth_mask, style
    )
    return _composite_patch(
        moustache_frame, "goatee", anchors.goatee, mouth_mask, style
    )
