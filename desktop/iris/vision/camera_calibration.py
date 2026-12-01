"""Estimate the webcam projection used by the live AR compositor.

MediaPipe's face transform is metric, but the 2D preview must use the same
camera focal length and principal point. A fixed QML FOV breaks that agreement
when the webcam negotiates a different resolution or sensor crop.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike


# Vertices from MediaPipe's canonical_face_model.obj, indexed by Face Mesh ID.
# They are metric coordinates in centimeters and are used only for calibration.
_CALIBRATION_IDS = np.array([1, 33, 61, 152, 263, 291], dtype=np.int64)
_CANONICAL_POINTS_CM = np.array(
    [
        (0.0, -1.126865, 7.475604),
        (-4.445859, 2.663991, 3.173422),
        (-2.456206, -4.342621, 4.283884),
        (0.0, -9.403378, 4.264492),
        (4.445859, 2.663991, 3.173422),
        (2.456206, -4.342621, 4.283884),
    ],
    dtype=np.float64,
)


@dataclass(frozen=True, slots=True)
class CameraProjection:
    """Perspective projection calibrated from one face and one camera frame."""

    focal_x_px: float
    focal_y_px: float
    principal_x_px: float
    principal_y_px: float
    frame_width: int
    frame_height: int
    reprojection_error_px: float

    @property
    def vertical_fov_degrees(self) -> float:
        return float(
            2.0 * np.degrees(np.arctan(self.frame_height / (2.0 * self.focal_y_px)))
        )

    @property
    def principal_x_normalized(self) -> float:
        return self.principal_x_px / self.frame_width

    @property
    def principal_y_normalized(self) -> float:
        return self.principal_y_px / self.frame_height


def estimate_camera_projection(
    face_landmarks: ArrayLike,
    facial_transformation_matrix: ArrayLike,
    frame_width: int,
    frame_height: int,
) -> CameraProjection | None:
    """Estimate focal lengths and principal point from canonical/runtime points.

    `face_landmarks` must be MediaPipe normalized landmarks (x,y in [0,1]);
    the transformation matrix maps the canonical face into camera metric space.
    The camera convention is +X right, +Y up, looking down -Z.
    """
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("frame dimensions must be positive")
    landmarks = np.asarray(face_landmarks, dtype=np.float64)
    matrix = np.asarray(facial_transformation_matrix, dtype=np.float64)
    if landmarks.ndim != 2 or landmarks.shape[0] <= int(_CALIBRATION_IDS.max()) or landmarks.shape[1] < 2:
        return None
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        return None
    if not np.isfinite(landmarks[_CALIBRATION_IDS, :2]).all():
        return None
    if not np.allclose(matrix[3], (0.0, 0.0, 0.0, 1.0), atol=1e-4):
        return None

    camera_points = (
        matrix[:3, :3] @ _CANONICAL_POINTS_CM.T
    ).T + matrix[:3, 3]
    depth = -camera_points[:, 2]
    if np.any(depth <= 1e-3):
        return None

    normalized_x = camera_points[:, 0] / depth
    normalized_y = -camera_points[:, 1] / depth
    observed_x = landmarks[_CALIBRATION_IDS, 0] * frame_width
    observed_y = landmarks[_CALIBRATION_IDS, 1] * frame_height

    x_design = np.column_stack((normalized_x, np.ones_like(normalized_x)))
    y_design = np.column_stack((normalized_y, np.ones_like(normalized_y)))
    focal_x, principal_x = np.linalg.lstsq(x_design, observed_x, rcond=None)[0]
    focal_y, principal_y = np.linalg.lstsq(y_design, observed_y, rcond=None)[0]
    if not np.isfinite((focal_x, focal_y, principal_x, principal_y)).all():
        return None
    if focal_x <= 0 or focal_y <= 0:
        return None
    if not (0.15 * frame_width <= focal_x <= 3.0 * frame_width):
        return None
    if not (0.15 * frame_height <= focal_y <= 3.0 * frame_height):
        return None

    error_x = x_design @ np.array([focal_x, principal_x]) - observed_x
    error_y = y_design @ np.array([focal_y, principal_y]) - observed_y
    error = float(np.sqrt(np.mean(np.concatenate((error_x**2, error_y**2)))))
    if error > 0.05 * max(frame_width, frame_height):
        return None

    return CameraProjection(
        focal_x_px=float(focal_x),
        focal_y_px=float(focal_y),
        principal_x_px=float(principal_x),
        principal_y_px=float(principal_y),
        frame_width=int(frame_width),
        frame_height=int(frame_height),
        reprojection_error_px=error,
    )


class CameraProjectionCalibrator:
    """Robustly median-filter per-frame projection estimates."""

    def __init__(self, window_size: int = 12, min_samples: int = 3) -> None:
        if window_size < 1 or min_samples < 1 or min_samples > window_size:
            raise ValueError("require 1 <= min_samples <= window_size")
        self._samples: deque[CameraProjection] = deque(maxlen=window_size)
        self.min_samples = min_samples

    def reset(self) -> None:
        self._samples.clear()

    def update(
        self,
        face_landmarks: ArrayLike,
        facial_transformation_matrix: ArrayLike,
        frame_width: int,
        frame_height: int,
    ) -> CameraProjection | None:
        estimate = estimate_camera_projection(
            face_landmarks,
            facial_transformation_matrix,
            frame_width,
            frame_height,
        )
        if estimate is None:
            return None
        self._samples.append(estimate)
        if len(self._samples) < self.min_samples:
            return None
        values = np.array(
            [
                (
                    item.focal_x_px,
                    item.focal_y_px,
                    item.principal_x_px,
                    item.principal_y_px,
                    item.reprojection_error_px,
                )
                for item in self._samples
            ],
            dtype=np.float64,
        )
        median = np.median(values, axis=0)
        return CameraProjection(
            focal_x_px=float(median[0]),
            focal_y_px=float(median[1]),
            principal_x_px=float(median[2]),
            principal_y_px=float(median[3]),
            frame_width=frame_width,
            frame_height=frame_height,
            reprojection_error_px=float(median[4]),
        )
