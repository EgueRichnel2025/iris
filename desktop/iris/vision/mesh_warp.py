"""Piecewise-affine image warping over a reusable facial mesh."""

from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.face_mesh import FaceMesh


def _validate_frame(frame_bgr: NDArray[np.uint8]) -> None:
    if (
        not isinstance(frame_bgr, np.ndarray)
        or frame_bgr.ndim != 3
        or frame_bgr.shape[2] != 3
        or frame_bgr.size == 0
        or frame_bgr.dtype != np.uint8
    ):
        raise ValueError("frame_bgr must be a non-empty HxWx3 uint8 image")


def _validate_mesh_pair(
    source_mesh: FaceMesh,
    target_mesh: FaceMesh,
) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.int32]]:
    source = np.asarray(source_mesh.vertices, dtype=np.float32)
    target = np.asarray(target_mesh.vertices, dtype=np.float32)
    triangles = np.asarray(source_mesh.triangles, dtype=np.int32)
    target_triangles = np.asarray(target_mesh.triangles, dtype=np.int32)

    if (
        source.ndim != 2
        or source.shape[1] != 2
        or target.shape != source.shape
        or not np.isfinite(source).all()
        or not np.isfinite(target).all()
    ):
        raise ValueError("source and target meshes must have matching finite (N, 2) vertices")
    if (
        triangles.ndim != 2
        or triangles.shape[1] != 3
        or not np.array_equal(triangles, target_triangles)
        or np.any(triangles < 0)
        or np.any(triangles >= len(source))
    ):
        raise ValueError("source and target meshes must share one valid triangle topology")
    return source, target, triangles


def _signed_area_twice(points: NDArray[np.float32]) -> float:
    a, b, c = points
    return float(
        (b[0] - a[0]) * (c[1] - a[1])
        - (b[1] - a[1]) * (c[0] - a[0])
    )


def warp_face_mesh(
    frame_bgr: NDArray[np.uint8],
    source_mesh: FaceMesh,
    target_mesh: FaceMesh,
    *,
    triangle_mask: NDArray[np.bool_] | None = None,
) -> NDArray[np.uint8]:
    """Warp source triangles onto target vertices without changing outside pixels.

    Both meshes must use the same landmark-index topology. Folded, degenerate,
    or fully off-frame triangles are skipped. An optional boolean mask selects
    which triangles are allowed to deform, enabling region-specific effects.
    """
    _validate_frame(frame_bgr)
    source, target, triangles = _validate_mesh_pair(source_mesh, target_mesh)

    if triangle_mask is None:
        selected = np.ones(len(triangles), dtype=bool)
    else:
        selected = np.asarray(triangle_mask)
        if selected.dtype != np.bool_ or selected.shape != (len(triangles),):
            raise ValueError("triangle_mask must be a boolean array with one value per triangle")

    height, width = frame_bgr.shape[:2]
    output = frame_bgr.copy()

    for triangle_index in np.flatnonzero(selected):
        indices = triangles[triangle_index]
        source_triangle = source[indices]
        target_triangle = target[indices]

        source_area = _signed_area_twice(source_triangle)
        target_area = _signed_area_twice(target_triangle)
        if (
            abs(source_area) < 0.5
            or abs(target_area) < 0.5
            or source_area * target_area <= 0.0
        ):
            continue

        sx, sy, sw, sh = cv2.boundingRect(source_triangle)
        dx, dy, dw, dh = cv2.boundingRect(target_triangle)
        source_left = max(0, sx)
        source_top = max(0, sy)
        source_right = min(width, sx + sw)
        source_bottom = min(height, sy + sh)
        dest_left = max(0, dx)
        dest_top = max(0, dy)
        dest_right = min(width, dx + dw)
        dest_bottom = min(height, dy + dh)

        if (
            source_right <= source_left
            or source_bottom <= source_top
            or dest_right <= dest_left
            or dest_bottom <= dest_top
        ):
            continue

        source_roi = frame_bgr[source_top:source_bottom, source_left:source_right]
        source_local = source_triangle - np.asarray(
            (source_left, source_top), dtype=np.float32
        )
        target_local = target_triangle - np.asarray(
            (dest_left, dest_top), dtype=np.float32
        )
        transform = cv2.getAffineTransform(source_local, target_local)
        roi_width = dest_right - dest_left
        roi_height = dest_bottom - dest_top
        warped = cv2.warpAffine(
            source_roi,
            transform,
            (roi_width, roi_height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT_101,
        )

        mask = np.zeros((roi_height, roi_width), dtype=np.uint8)
        cv2.fillConvexPoly(
            mask,
            np.rint(target_local).astype(np.int32),
            255,
            lineType=cv2.LINE_AA,
        )
        alpha = mask.astype(np.float32)[..., None] / 255.0
        output_roi = output[dest_top:dest_bottom, dest_left:dest_right]
        blended = (
            output_roi.astype(np.float32) * (1.0 - alpha)
            + warped.astype(np.float32) * alpha
        )
        output_roi[:] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)

    return output
