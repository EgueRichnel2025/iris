"""Head-level accessory binding estimated from MediaPipe's live face mesh.

MediaPipe Face Landmarker supplies facial-surface points, not anatomical ear
landmarks. This module therefore keeps observed temple/cheek anchors separate
from estimated ear-root and rear-skull guides. The latter are geometric
extrapolations and must not be treated as detected ears.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
from numpy.typing import ArrayLike, NDArray

from iris.vision.camera_calibration import CameraProjection
from iris.vision.face_binding import build_face_binding


class HeadAnchor(str, Enum):
    HEAD_CENTER = "head_center"
    LEFT_TEMPLE = "left_temple"
    RIGHT_TEMPLE = "right_temple"
    LEFT_CHEEK = "left_cheek"
    RIGHT_CHEEK = "right_cheek"
    LEFT_EAR_ROOT_ESTIMATE = "left_ear_root_estimate"
    RIGHT_EAR_ROOT_ESTIMATE = "right_ear_root_estimate"
    BACK_OF_HEAD_ESTIMATE = "back_of_head_estimate"


@dataclass(frozen=True, slots=True)
class HeadBindingConfig:
    """Dimensionless offsets used only to estimate unobserved head regions."""

    ear_outset_ratio: float = 0.07
    ear_posterior_ratio: float = 0.16
    ear_drop_ratio: float = 0.035
    skull_back_ratio: float = 0.38

    def __post_init__(self) -> None:
        ratios = (
            self.ear_outset_ratio,
            self.ear_posterior_ratio,
            self.ear_drop_ratio,
            self.skull_back_ratio,
        )
        if not np.isfinite(ratios).all() or any(value < 0.0 for value in ratios):
            raise ValueError("head-binding ratios must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class HeadBindingPose:
    """One head pose with observed and estimated anchors in centimetres."""

    transform: NDArray[np.float64]
    rotation: NDArray[np.float64]
    translation: NDArray[np.float64]
    uniform_scale: float
    face_width_cm: float
    anchors_local_cm: dict[HeadAnchor, NDArray[np.float64]]
    anchors_camera_cm: dict[HeadAnchor, NDArray[np.float64]]
    projection_error_px: float

    def anchor(
        self, name: HeadAnchor, *, space: str = "camera"
    ) -> NDArray[np.float64]:
        """Return a copy of a named anchor in local-face or camera coordinates."""
        if space == "camera":
            anchors = self.anchors_camera_cm
        elif space == "local":
            anchors = self.anchors_local_cm
        else:
            raise ValueError("space must be 'camera' or 'local'")
        return anchors[name].copy()

    def transform_local_point(self, point_cm: ArrayLike) -> NDArray[np.float64]:
        """Transform a point from canonical head centimetres to camera space."""
        point = np.asarray(point_cm, dtype=np.float64)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("point_cm must be a finite 3D vector")
        return self.rotation @ (point * self.uniform_scale) + self.translation


# These four points are part of MediaPipe's documented face-oval contour.
# 127/356 are the upper lateral contour; 234/454 are the cheek-side contour.
UPPER_SIDE_LANDMARK_IDS = (127, 356)
CHEEK_SIDE_LANDMARK_IDS = (234, 454)
_REQUIRED_LANDMARK_COUNT = max(*UPPER_SIDE_LANDMARK_IDS, *CHEEK_SIDE_LANDMARK_IDS) + 1


def _landmark_to_camera(
    landmark: NDArray[np.float64],
    *,
    translation: NDArray[np.float64],
    projection: CameraProjection,
) -> NDArray[np.float64] | None:
    """Unproject a normalized MediaPipe landmark using its relative z value.

    MediaPipe's z is relative to the head origin and scaled like normalized x.
    The face-origin depth supplies the metric scale; the recovered landmark
    depth is then used for x/y unprojection.
    """
    x_norm, y_norm, z_norm = (float(value) for value in landmark)
    reference_depth = -float(translation[2])
    if reference_depth <= 1e-3:
        return None

    z_camera = (
        float(translation[2])
        - z_norm * projection.frame_width * reference_depth / projection.focal_x_px
    )
    depth = -z_camera
    if not np.isfinite(depth) or depth <= 1e-3:
        return None

    x_camera = (
        x_norm * projection.frame_width - projection.principal_x_px
    ) * depth / projection.focal_x_px
    y_camera = (
        projection.principal_y_px - y_norm * projection.frame_height
    ) * depth / projection.focal_y_px
    point = np.array((x_camera, y_camera, z_camera), dtype=np.float64)
    return point if np.isfinite(point).all() else None


def build_head_binding(
    face_landmarks: ArrayLike,
    facial_transformation_matrix: ArrayLike,
    projection: CameraProjection,
    *,
    config: HeadBindingConfig = HeadBindingConfig(),
) -> HeadBindingPose | None:
    """Build observed temple/cheek anchors and estimated ear/skull guides.

    Input landmarks must be MediaPipe normalized 3D face landmarks. The
    canonical-to-camera matrix and calibrated camera projection must refer to
    the same frame and image dimensions. Returns None for incomplete or
    geometrically invalid tracking data.
    """
    landmarks = np.asarray(face_landmarks, dtype=np.float64)
    if (
        landmarks.ndim != 2
        or landmarks.shape[0] < _REQUIRED_LANDMARK_COUNT
        or landmarks.shape[1] != 3
    ):
        return None

    matrix = np.asarray(facial_transformation_matrix, dtype=np.float64)
    try:
        face_binding = build_face_binding(matrix)
    except (TypeError, ValueError):
        return None

    if (
        projection.frame_width <= 0
        or projection.frame_height <= 0
        or projection.focal_x_px <= 0
        or projection.focal_y_px <= 0
        or not np.isfinite(
            (
                projection.focal_x_px,
                projection.focal_y_px,
                projection.principal_x_px,
                projection.principal_y_px,
                projection.reprojection_error_px,
            )
        ).all()
    ):
        return None

    ids = (*UPPER_SIDE_LANDMARK_IDS, *CHEEK_SIDE_LANDMARK_IDS)
    selected = landmarks[np.asarray(ids)]
    if not np.isfinite(selected).all():
        return None
    if np.any(selected[:, 0] < -0.1) or np.any(selected[:, 0] > 1.1):
        return None
    if np.any(selected[:, 1] < -0.1) or np.any(selected[:, 1] > 1.1):
        return None

    observed_local: dict[int, NDArray[np.float64]] = {}
    for landmark_id in ids:
        camera_point = _landmark_to_camera(
            landmarks[landmark_id],
            translation=face_binding.translation,
            projection=projection,
        )
        if camera_point is None:
            return None
        local_point = (
            face_binding.rotation.T
            @ (camera_point - face_binding.translation)
            / face_binding.uniform_scale
        )
        if not np.isfinite(local_point).all():
            return None
        observed_local[landmark_id] = local_point

    upper = sorted(
        (observed_local[index] for index in UPPER_SIDE_LANDMARK_IDS),
        key=lambda point: float(point[0]),
    )
    cheeks = sorted(
        (observed_local[index] for index in CHEEK_SIDE_LANDMARK_IDS),
        key=lambda point: float(point[0]),
    )
    left_temple, right_temple = upper
    left_cheek, right_cheek = cheeks

    upper_width = float(right_temple[0] - left_temple[0])
    cheek_width = float(right_cheek[0] - left_cheek[0])
    if not (4.0 <= upper_width <= 20.0 and 4.0 <= cheek_width <= 22.0):
        return None
    face_width = 0.75 * upper_width + 0.25 * cheek_width

    # The ear roots are deliberately labelled estimates: MediaPipe's face
    # mesh does not observe the ears. Ratios scale the extrapolation per face.
    lateral = face_width * config.ear_outset_ratio
    posterior = face_width * config.ear_posterior_ratio
    drop = face_width * config.ear_drop_ratio
    left_ear = left_temple + np.array((-lateral, -drop, -posterior))
    right_ear = right_temple + np.array((lateral, -drop, -posterior))
    head_back = (left_ear + right_ear) * 0.5
    head_back = head_back + np.array((0.0, 0.0, -face_width * config.skull_back_ratio))
    head_center = (left_temple + right_temple) * 0.5

    local_anchors = {
        HeadAnchor.HEAD_CENTER: head_center,
        HeadAnchor.LEFT_TEMPLE: left_temple,
        HeadAnchor.RIGHT_TEMPLE: right_temple,
        HeadAnchor.LEFT_CHEEK: left_cheek,
        HeadAnchor.RIGHT_CHEEK: right_cheek,
        HeadAnchor.LEFT_EAR_ROOT_ESTIMATE: left_ear,
        HeadAnchor.RIGHT_EAR_ROOT_ESTIMATE: right_ear,
        HeadAnchor.BACK_OF_HEAD_ESTIMATE: head_back,
    }
    camera_anchors = {
        name: face_binding.rotation @ (point * face_binding.uniform_scale)
        + face_binding.translation
        for name, point in local_anchors.items()
    }

    return HeadBindingPose(
        transform=face_binding.transform.copy(),
        rotation=face_binding.rotation.copy(),
        translation=face_binding.translation.copy(),
        uniform_scale=face_binding.uniform_scale,
        face_width_cm=face_width,
        anchors_local_cm={
            name: point.copy() for name, point in local_anchors.items()
        },
        anchors_camera_cm={
            name: point.copy() for name, point in camera_anchors.items()
        },
        projection_error_px=float(projection.reprojection_error_px),
    )
