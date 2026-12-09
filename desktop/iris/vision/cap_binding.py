"""Initial head-relative fit for the IRIS baseball-cap GLB accessory.

The ratios below are a first geometric fit. They must be validated against
live frontal and profile camera views before the cap is treated as finished.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from iris.vision.camera_calibration import CameraProjection
from iris.vision.head_binding import HeadAnchor, build_head_binding


CAP_MODEL_WIDTH_M = 1.2182261944


@dataclass(frozen=True, slots=True)
class CapBindingConfig:
    """Initial placement ratios relative to the observed upper-face width."""

    target_width_ratio: float = 1.25
    root_lift_ratio: float = 1.05
    root_rearward_ratio: float = 0.72
    model_yaw_correction_degrees: float = 0.0

    def __post_init__(self) -> None:
        ratios = (
            self.target_width_ratio,
            self.root_lift_ratio,
            self.root_rearward_ratio,
        )
        if (
            not np.isfinite((*ratios, self.model_yaw_correction_degrees)).all()
            or any(value <= 0.0 for value in ratios)
        ):
            raise ValueError("cap binding ratios must be finite and positive; yaw must be finite")


@dataclass(frozen=True, slots=True)
class CapBindingPose:
    """One head-relative cap pose in the camera's scene coordinates."""

    position_cm: NDArray[np.float64]
    rotation: NDArray[np.float64]
    scale_scene_units: float
    face_width_cm: float


def estimate_cap_binding_pose(
    face_landmarks,
    facial_transformation_matrix,
    projection: CameraProjection,
    *,
    config: CapBindingConfig = CapBindingConfig(),
) -> CapBindingPose | None:
    """Estimate the cap root from the upper face contour and face transform.

    The cap GLB is authored in meters with Y up and its visor along local +Z.
    This is already aligned with the canonical forward direction of the tracked
    face, so no extra yaw is applied. The root is lifted and moved rearward from
    the observed upper-side midpoint.
    """
    head = build_head_binding(
        face_landmarks,
        facial_transformation_matrix,
        projection,
    )
    if head is None:
        return None

    width_cm = float(head.face_width_cm)
    if not np.isfinite(width_cm) or width_cm <= 0.0:
        return None

    head_center = head.anchor(HeadAnchor.HEAD_CENTER, space="local")
    local_root = head_center + np.array(
        (
            0.0,
            width_cm * config.root_lift_ratio,
            -width_cm * config.root_rearward_ratio,
        ),
        dtype=np.float64,
    )
    position = head.transform_local_point(local_root)

    # Qt scene coordinates use the same centimetre scale as the face pose.
    # The GLB width is in meters, so this produces a uniform GLB-to-scene scale.
    scale = (
        width_cm
        * head.uniform_scale
        * config.target_width_ratio
        / CAP_MODEL_WIDTH_M
    )
    if (
        position.shape != (3,)
        or not np.isfinite(position).all()
        or not np.isfinite(scale)
        or scale <= 0.0
    ):
        return None

    return CapBindingPose(
        position_cm=position,
        rotation=head.rotation.copy(),
        scale_scene_units=float(scale),
        face_width_cm=width_cm,
    )
