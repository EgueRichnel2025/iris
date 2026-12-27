"""Reusable 2D facial-mesh topology for landmark-based image warping.

The topology is triangulated once from a reference face and can then be
projected onto later landmark sets without changing triangle connectivity.
It is a Delaunay mesh of the supplied landmarks, not MediaPipe's canonical
FACEMESH_TESSELATION connectivity.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class FaceMesh:
    """A projected facial mesh for one frame (pixel vertices + fixed indices)."""

    vertices: NDArray[np.float32]
    triangles: NDArray[np.int32]


@dataclass(frozen=True, slots=True)
class FaceMeshTopology:
    """Stable triangle indices derived from a reference landmark frame."""

    landmark_count: int
    triangles: NDArray[np.int32]

    def __post_init__(self) -> None:
        triangles = np.asarray(self.triangles, dtype=np.int32)
        if triangles.ndim != 2 or triangles.shape[1] != 3 or len(triangles) == 0:
            raise ValueError("triangles must be a non-empty (M, 3) array")
        if self.landmark_count < 3:
            raise ValueError("landmark_count must be at least 3")
        if np.any(triangles < 0) or np.any(triangles >= self.landmark_count):
            raise ValueError("triangle indices must reference existing landmarks")
        if np.any(
            (triangles[:, 0] == triangles[:, 1])
            | (triangles[:, 1] == triangles[:, 2])
            | (triangles[:, 2] == triangles[:, 0])
        ):
            raise ValueError("each triangle must contain three distinct indices")
        frozen = np.ascontiguousarray(triangles).copy()
        frozen.setflags(write=False)
        object.__setattr__(self, "triangles", frozen)

    def project(
        self,
        landmarks: NDArray[np.floating],
        frame_size: tuple[int, int],
    ) -> FaceMesh:
        """Project a later landmark frame onto this fixed topology.

        Args:
            landmarks: MediaPipe-style normalized coordinates (N, 2) or (N, 3).
            frame_size: (width, height) of the image receiving the mesh.
        """
        vertices = _landmarks_to_pixels(landmarks, frame_size)
        if len(vertices) != self.landmark_count:
            raise ValueError(
                f"expected {self.landmark_count} landmarks, got {len(vertices)}"
            )
        return FaceMesh(vertices=vertices, triangles=self.triangles)


def _validate_frame_size(frame_size: tuple[int, int]) -> tuple[int, int]:
    if (
        not isinstance(frame_size, (tuple, list))
        or len(frame_size) != 2
        or any(isinstance(value, bool) or not isinstance(value, (int, np.integer)) for value in frame_size)
    ):
        raise ValueError("frame_size must be a (width, height) pair of integers")
    width, height = int(frame_size[0]), int(frame_size[1])
    if width <= 0 or height <= 0:
        raise ValueError("frame dimensions must be positive")
    return width, height


def _validate_landmarks(
    landmarks: NDArray[np.floating],
) -> NDArray[np.float32]:
    points = np.asarray(landmarks)
    if (
        points.ndim != 2
        or points.shape[0] < 3
        or points.shape[1] not in (2, 3)
        or not np.issubdtype(points.dtype, np.number)
        or not np.isrealobj(points)
        or not np.isfinite(points).all()
    ):
        raise ValueError("landmarks must be a finite numeric (N>=3, 2|3) array")
    return np.asarray(points[:, :2], dtype=np.float32)


def _landmarks_to_pixels(
    landmarks: NDArray[np.floating],
    frame_size: tuple[int, int],
) -> NDArray[np.float32]:
    width, height = _validate_frame_size(frame_size)
    normalized = _validate_landmarks(landmarks)
    scale = np.asarray((width, height), dtype=np.float32)
    return np.ascontiguousarray(normalized * scale, dtype=np.float32)


def build_face_mesh_topology(
    reference_landmarks: NDArray[np.floating],
    frame_size: tuple[int, int],
) -> FaceMeshTopology:
    """Triangulate a reference face once and retain stable landmark indices.

    OpenCV Subdiv2D builds a Delaunay triangulation over the unique reference
    points. Coordinates are translated into a padded local rectangle so
    landmarks at or slightly beyond the image border remain insertable.
    """
    pixels = _landmarks_to_pixels(reference_landmarks, frame_size)

    unique_points: list[tuple[float, float]] = []
    original_indices: list[int] = []
    seen: set[tuple[float, float]] = set()
    for index, point in enumerate(pixels):
        # Sub-pixel duplicate filtering avoids Subdiv2D duplicate-vertex errors.
        key = (round(float(point[0]), 4), round(float(point[1]), 4))
        if key in seen:
            continue
        seen.add(key)
        unique_points.append((float(point[0]), float(point[1])))
        original_indices.append(index)

    if len(unique_points) < 3:
        raise ValueError("at least three unique landmarks are required")

    unique_array = np.asarray(unique_points, dtype=np.float32)
    minimum = np.floor(unique_array.min(axis=0)).astype(np.int32)
    maximum = np.ceil(unique_array.max(axis=0)).astype(np.int32)
    local = unique_array - minimum.astype(np.float32) + 1.0
    rect_width = max(3, int(maximum[0] - minimum[0] + 3))
    rect_height = max(3, int(maximum[1] - minimum[1] + 3))

    try:
        subdiv = cv2.Subdiv2D((0, 0, rect_width, rect_height))
        for x, y in local:
            subdiv.insert((float(x), float(y)))
        raw_triangles = np.asarray(subdiv.getTriangleList(), dtype=np.float32)
    except cv2.error as exc:
        raise ValueError("reference landmarks could not be triangulated") from exc

    if raw_triangles.size == 0:
        raise ValueError("reference landmarks do not form a 2D triangular mesh")

    mapped: set[tuple[int, int, int]] = set()
    triangles: list[tuple[int, int, int]] = []
    for raw in raw_triangles.reshape(-1, 3, 2):
        indices: list[int] = []
        valid = True
        for vertex in raw:
            distances = np.sum((local - vertex) ** 2, axis=1)
            nearest = int(np.argmin(distances))
            if float(distances[nearest]) > 0.05 ** 2:
                valid = False
                break
            indices.append(original_indices[nearest])
        if not valid or len(set(indices)) != 3:
            continue

        a, b, c = (pixels[index] for index in indices)
        signed_area_twice = float(
            (b[0] - a[0]) * (c[1] - a[1])
            - (b[1] - a[1]) * (c[0] - a[0])
        )
        if abs(signed_area_twice) <= 1e-4:
            continue
        if signed_area_twice < 0.0:
            indices[1], indices[2] = indices[2], indices[1]

        key = tuple(sorted(indices))
        if key in mapped:
            continue
        mapped.add(key)
        triangles.append(tuple(indices))

    if not triangles:
        raise ValueError("reference landmarks do not form a usable triangular mesh")

    triangles.sort(key=lambda triangle: tuple(sorted(triangle)))
    return FaceMeshTopology(
        landmark_count=len(pixels),
        triangles=np.asarray(triangles, dtype=np.int32),
    )
