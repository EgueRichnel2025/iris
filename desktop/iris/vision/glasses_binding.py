"""Face-bound glasses placement inspired by Lens Studio / Effect House anchors.

The full glasses rig follows the tracked head pose, while its optical centers
are fitted to the live left/right eye anchors every frame. The canonical face
coordinates are from MediaPipe's canonical_face_model.obj.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from iris.vision.camera_calibration import CameraProjection


CANONICAL_LEFT_EYE_CENTER_CM = np.array(
    [-3.1511455, 2.6246180, 3.4656630], dtype=np.float64
)
CANONICAL_RIGHT_EYE_CENTER_CM = np.array(
    [3.1511455, 2.6246180, 3.4656630], dtype=np.float64
)
CANONICAL_EYE_SPACING_CM = float(
    np.linalg.norm(CANONICAL_RIGHT_EYE_CENTER_CM - CANONICAL_LEFT_EYE_CENTER_CM)
)

# Measured from the two lens meshes in the IRIS GLB after its root-node
# translation. Their optical centers are at x=-35.4951 mm and +35.5058 mm.
GLB_LENS_CENTER_SPACING_METERS = 0.0710009
# Geometric midpoint of the two lens centers in the GLB's root-local frame.
GLB_LENS_MIDPOINT_METERS = np.array([0.0, 0.023, 0.0], dtype=np.float64)

# Attachment offsets for the independently loaded temple GLBs (meters).
# The front and split-temple GLBs all retain the same root translation
# [0, -0.027, 0]. Since RuntimeLoader applies that translation to each model,
# it cancels when positioning one model relative to the other. The split
# temple meshes are re-centered around their hinge: matching their vertices
# against the complete front-model temple geometry requires offsets
# x=+/-0.060 m and y=0.049 m (not y=0.022 m).
GLB_LEFT_TEMPLE_HINGE_METERS = np.array([-0.060, 0.049, 0.0], dtype=np.float64)
GLB_RIGHT_TEMPLE_HINGE_METERS = np.array([0.060, 0.049, 0.0], dtype=np.float64)

# Move the lens plane slightly toward the camera from the detected eye surface.
LENS_CLEARANCE_CM = 0.35

LEFT_EYE_LANDMARKS = (33, 133)
RIGHT_EYE_LANDMARKS = (263, 362)


@dataclass(frozen=True, slots=True)
class GlassesBindingPose:
    """Per-frame model pose in MediaPipe camera coordinates (centimeters)."""

    position_cm: NDArray[np.float64]
    rotation: NDArray[np.float64]
    scale_scene_units: float
    eye_spacing_cm: float
    reprojection_error_px: float


def _proper_rotation(matrix: NDArray[np.float64]) -> NDArray[np.float64]:
    """Remove similarity scale/shear and return a right-handed rotation."""
    basis = matrix[:3, :3]
    u, _, vt = np.linalg.svd(basis)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    return rotation


def _eye_anchor_camera_position(
    landmarks: NDArray[np.float64],
    ids: tuple[int, int],
    canonical_eye_center: NDArray[np.float64],
    face_matrix: NDArray[np.float64],
    projection: CameraProjection,
) -> NDArray[np.float64] | None:
    """Use observed eye x/y plus canonical-to-runtime depth to form a 3D anchor."""
    canonical_h = np.append(canonical_eye_center, 1.0)
    predicted = face_matrix @ canonical_h
    depth = -float(predicted[2])
    if not np.isfinite(depth) or depth <= 1e-3:
        return None

    # Average the two eye corners in normalized image coordinates. Landmark
    # z is intentionally not treated as metric; the pose matrix supplies depth.
    observed = np.mean(landmarks[np.asarray(ids), :2], axis=0)
    if not np.isfinite(observed).all():
        return None
    u = float(observed[0]) * projection.frame_width
    v = float(observed[1]) * projection.frame_height
    x = (u - projection.principal_x_px) * depth / projection.focal_x_px
    y = (projection.principal_y_px - v) * depth / projection.focal_y_px
    return np.array([x, y, float(predicted[2])], dtype=np.float64)


def estimate_glasses_binding_pose(
    face_landmarks: ArrayLike,
    facial_transformation_matrix: ArrayLike,
    projection: CameraProjection,
) -> GlassesBindingPose | None:
    """Fit the GLB optical centers to the user's live eye anchors.

    This mirrors the useful parts of social AR face/head binding:
    - the complete accessory inherits head orientation;
    - left/right eye anchors determine its optical-center spacing and center;
    - model size is estimated per face rather than being a fixed percentage.
    """
    landmarks = np.asarray(face_landmarks, dtype=np.float64)
    face_matrix = np.asarray(facial_transformation_matrix, dtype=np.float64)
    if landmarks.ndim != 2 or landmarks.shape[0] < 363 or landmarks.shape[1] < 2:
        return None
    if not np.isfinite(landmarks[[33, 133, 263, 362], :2]).all():
        return None
    if face_matrix.shape != (4, 4) or not np.isfinite(face_matrix).all():
        return None
    if not np.allclose(face_matrix[3], (0.0, 0.0, 0.0, 1.0), atol=1e-4):
        return None
    if min(projection.focal_x_px, projection.focal_y_px) <= 0:
        return None

    left_eye = _eye_anchor_camera_position(
        landmarks, LEFT_EYE_LANDMARKS, CANONICAL_LEFT_EYE_CENTER_CM,
        face_matrix, projection,
    )
    right_eye = _eye_anchor_camera_position(
        landmarks, RIGHT_EYE_LANDMARKS, CANONICAL_RIGHT_EYE_CENTER_CM,
        face_matrix, projection,
    )
    if left_eye is None or right_eye is None:
        return None

    eye_vector = right_eye - left_eye
    eye_spacing_cm = float(np.linalg.norm(eye_vector))
    if not np.isfinite(eye_spacing_cm) or not 4.0 <= eye_spacing_cm <= 9.5:
        return None

    # glTF coordinates are meters; the Qt scene is in centimeters. This
    # conversion is derived from the measured 71.0009 mm lens-center spacing.
    scale = eye_spacing_cm / GLB_LENS_CENTER_SPACING_METERS
    if not 65.0 <= scale <= 125.0:
        return None

    rotation = _proper_rotation(face_matrix)
    eye_midpoint = (left_eye + right_eye) * 0.5
    model_center_cm = GLB_LENS_MIDPOINT_METERS * scale
    clearance_local_cm = np.array([0.0, 0.0, LENS_CLEARANCE_CM], dtype=np.float64)
    position = eye_midpoint - rotation @ model_center_cm + rotation @ clearance_local_cm

    return GlassesBindingPose(
        position_cm=position,
        rotation=rotation,
        scale_scene_units=float(scale),
        eye_spacing_cm=eye_spacing_cm,
        reprojection_error_px=float(projection.reprojection_error_px),
    )
