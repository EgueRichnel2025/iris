"""Deterministic geometric replay from raw MediaPipe outputs.

This deliberately does not run MediaPipe. It replays the recorded raw
landmarks and face matrices through IRIS's current temporal smoothing,
projection calibration, and glasses binding path.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

from iris.qt_quick_glasses import FacePoseSmoother, compute_smoothed_glasses_pose
from iris.vision.camera_calibration import CameraProjection, CameraProjectionCalibrator
from iris.vision.smoothing import LandmarkSmoother


@dataclass(frozen=True, slots=True)
class GeometryReplayOutput:
    """Final smoothed live-view values for one accepted geometry frame."""

    frame_id: int
    timestamp_ms: int
    position_cm: np.ndarray
    rotation_wxyz: np.ndarray
    scale_scene_units: float
    left_temple_cm: np.ndarray
    right_temple_cm: np.ndarray
    projection: CameraProjection


class GeometryReplayProcessor:
    """Replay raw landmarks/matrices with the same stateful path as live IRIS."""

    def __init__(
        self,
        frame_width: int,
        frame_height: int,
        *,
        landmark_alpha: float = 0.65,
        pose_alpha: float = 0.35,
        projection_window_size: int = 12,
        projection_min_samples: int = 3,
    ) -> None:
        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("frame dimensions must be positive")
        self.frame_width = int(frame_width)
        self.frame_height = int(frame_height)
        self.landmark_smoother = LandmarkSmoother(alpha=landmark_alpha)
        self.projection_calibrator = CameraProjectionCalibrator(
            window_size=projection_window_size,
            min_samples=projection_min_samples,
        )
        self.pose_smoother = FacePoseSmoother(alpha=pose_alpha)
        self.current_projection: CameraProjection | None = None
        self._last_frame_id: int | None = None
        self._last_timestamp_ms: int | None = None

    def reset(self) -> None:
        """Reset all stateful stages, as at the beginning of a live session."""
        self.landmark_smoother.reset()
        self.projection_calibrator.reset()
        self.pose_smoother.reset()
        self.current_projection = None
        self._last_frame_id = None
        self._last_timestamp_ms = None

    def process_frame(
        self,
        frame_id: int,
        timestamp_ms: int,
        landmarks_raw: ArrayLike | None,
        face_matrix: ArrayLike | None,
    ) -> GeometryReplayOutput | None:
        """Process one recorded observation; gaps in frame_id are permitted.

        A missing face resets landmark, projection, and pose state. A face
        without a transformation matrix still updates landmark EMA, but the
        projection and pose states are reset just as in CameraThread's
        face_binding_updated(None) path.
        """
        frame_id = int(frame_id)
        timestamp_ms = int(timestamp_ms)
        if self._last_frame_id is not None and frame_id <= self._last_frame_id:
            raise ValueError("frame_id must increase; gaps are allowed")
        if self._last_timestamp_ms is not None and timestamp_ms <= self._last_timestamp_ms:
            raise ValueError("timestamp_ms must increase")
        self._last_frame_id = frame_id
        self._last_timestamp_ms = timestamp_ms

        if landmarks_raw is None:
            self.landmark_smoother.reset()
            self._reset_projection_and_pose()
            return None

        raw = np.asarray(landmarks_raw, dtype=np.float32)
        if raw.ndim != 2 or raw.shape[1] != 3 or raw.shape[0] == 0:
            raise ValueError("landmarks_raw must have shape (N, 3)")
        smoothed = self.landmark_smoother.smooth(raw)

        if face_matrix is None:
            self._reset_projection_and_pose()
            return None
        matrix = np.asarray(face_matrix, dtype=np.float32)
        if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
            self._reset_projection_and_pose()
            return None

        estimate = self.projection_calibrator.update(
            raw, matrix, self.frame_width, self.frame_height
        )
        if estimate is not None:
            self.current_projection = estimate
        if self.current_projection is None:
            return None

        pose = compute_smoothed_glasses_pose(
            smoothed, matrix, self.current_projection, self.pose_smoother
        )
        if pose is None:
            return None
        position, rotation, scale, temples = pose
        if temples is None:
            return None

        return GeometryReplayOutput(
            frame_id=frame_id,
            timestamp_ms=timestamp_ms,
            position_cm=np.asarray(
                (position.x(), position.y(), position.z()), dtype=np.float64
            ),
            rotation_wxyz=np.asarray(
                (rotation.scalar(), rotation.x(), rotation.y(), rotation.z()),
                dtype=np.float64,
            ),
            scale_scene_units=float(scale),
            left_temple_cm=np.asarray(
                (temples["left"].x(), temples["left"].y(), temples["left"].z()),
                dtype=np.float64,
            ),
            right_temple_cm=np.asarray(
                (temples["right"].x(), temples["right"].y(), temples["right"].z()),
                dtype=np.float64,
            ),
            projection=self.current_projection,
        )

    def _reset_projection_and_pose(self) -> None:
        self.projection_calibrator.reset()
        self.current_projection = None
        self.pose_smoother.reset()
