"""Generic MediaPipe face/head binding primitives for IRIS.

Coordinates follow MediaPipe's canonical face model (centimeters). The
facial transformation matrix maps canonical-face coordinates into the
runtime camera coordinate system. This module deliberately does not guess
anatomical ear positions: the side-of-head anchors are named TEMPLE and are
only attachment guides, not detected ear landmarks.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
from numpy.typing import ArrayLike, NDArray


class FaceAnchor(str, Enum):
    LEFT_EYE = "left_eye"
    RIGHT_EYE = "right_eye"
    EYE_MIDPOINT = "eye_midpoint"
    NOSE_BRIDGE = "nose_bridge"
    LEFT_TEMPLE = "left_temple"
    RIGHT_TEMPLE = "right_temple"
    FOREHEAD = "forehead"
    CHIN = "chin"


# Canonical vertex positions (cm) are sampled from MediaPipe's
# canonical_face_model.obj. Eye centers are midpoints of the eye corners.
_CANONICAL_ANCHORS: dict[FaceAnchor, NDArray[np.float64]] = {
    FaceAnchor.LEFT_EYE: np.array([-3.1511455, 2.6246180, 3.4656630]),
    FaceAnchor.RIGHT_EYE: np.array([3.1511455, 2.6246180, 3.4656630]),
    FaceAnchor.NOSE_BRIDGE: np.array([0.0, 2.473255, 5.788627]),
    FaceAnchor.LEFT_TEMPLE: np.array([-7.664182, 0.673132, -2.435867]),
    FaceAnchor.RIGHT_TEMPLE: np.array([7.664182, 0.673132, -2.435867]),
    FaceAnchor.FOREHEAD: np.array([0.0, 8.261778, 4.481535]),
    FaceAnchor.CHIN: np.array([0.0, -9.403378, 4.264492]),
}


@dataclass(frozen=True, slots=True)
class FaceBinding:
    """A single tracked face pose and its named 3D attachment anchors."""

    transform: NDArray[np.float64]
    rotation: NDArray[np.float64]
    translation: NDArray[np.float64]
    uniform_scale: float
    anchors: dict[FaceAnchor, NDArray[np.float64]]
    mesh_vertices: NDArray[np.float64] | None = None

    def anchor(self, name: FaceAnchor) -> NDArray[np.float64]:
        """Return a copy of an anchor in runtime camera coordinates."""
        if name is FaceAnchor.EYE_MIDPOINT:
            return (
                self.anchors[FaceAnchor.LEFT_EYE]
                + self.anchors[FaceAnchor.RIGHT_EYE]
            ) * 0.5
        return self.anchors[name].copy()

    def transform_local_point(self, point: ArrayLike) -> NDArray[np.float64]:
        """Transform a canonical-face point (cm) into camera coordinates."""
        local = np.asarray(point, dtype=np.float64)
        if local.shape != (3,) or not np.isfinite(local).all():
            raise ValueError("point must be a finite 3D vector")
        return (self.transform @ np.append(local, 1.0))[:3]


def _decompose_similarity(
    matrix: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64], float]:
    linear = matrix[:3, :3]
    u, singular_values, vt = np.linalg.svd(linear)
    scale = float(np.mean(singular_values))
    if scale <= 1e-8 or not np.isfinite(scale):
        raise ValueError("facial transformation matrix has degenerate scale")
    if float(np.max(np.abs(singular_values - scale))) > max(0.08 * scale, 1e-5):
        raise ValueError("facial transformation matrix is not a similarity transform")
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    if np.linalg.det(rotation) <= 0:
        raise ValueError("facial transformation matrix has invalid handedness")
    return rotation, matrix[:3, 3].copy(), scale


def build_face_binding(
    facial_transformation_matrix: ArrayLike,
    face_landmarks: ArrayLike | None = None,
) -> FaceBinding:
    """Build named 3D anchors from MediaPipe's canonical face transform.

    face_landmarks, when supplied, must be MediaPipe's normalized 468/478
    point array. It is retained as the live face mesh; the canonical transform
    is used for metric anchor placement and head orientation.
    """
    matrix = np.asarray(facial_transformation_matrix, dtype=np.float64)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("facial_transformation_matrix must be finite 4x4")
    if not np.allclose(matrix[3], (0.0, 0.0, 0.0, 1.0), atol=1e-4):
        raise ValueError("facial_transformation_matrix must be affine 4x4")

    rotation, translation, scale = _decompose_similarity(matrix)
    anchors = {
        name: (matrix @ np.append(point, 1.0))[:3]
        for name, point in _CANONICAL_ANCHORS.items()
    }

    mesh = None
    if face_landmarks is not None:
        mesh = np.asarray(face_landmarks, dtype=np.float64)
        if mesh.ndim != 2 or mesh.shape[0] < 468 or mesh.shape[1] != 3:
            raise ValueError("face_landmarks must have shape (>=468, 3)")
        if not np.isfinite(mesh).all():
            raise ValueError("face_landmarks must contain only finite values")
        mesh = mesh.copy()

    return FaceBinding(
        transform=matrix.copy(),
        rotation=rotation,
        translation=translation,
        uniform_scale=scale,
        anchors=anchors,
        mesh_vertices=mesh,
    )
