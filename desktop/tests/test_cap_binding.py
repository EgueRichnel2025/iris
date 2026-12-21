import numpy as np
import pytest

from iris.vision.cap_binding import (
    CAP_MODEL_WIDTH_M,
    CapBindingConfig,
    estimate_cap_binding_pose,
)
from test_head_binding import camera_projection, facial_matrix, synthetic_face


def test_cap_binding_returns_uniform_scale_from_face_width():
    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)
    pose = estimate_cap_binding_pose(landmarks, matrix, camera_projection())

    assert pose is not None
    assert pose.face_width_cm == pytest.approx(13.25, abs=1e-5)
    assert pose.scale_scene_units == pytest.approx(13.25 * 1.62 / CAP_MODEL_WIDTH_M)
    assert pose.position_cm.shape == (3,)
    assert pose.rotation.shape == (3, 3)


def test_cap_root_is_centered_lifted_and_rearward_from_upper_face():
    matrix = facial_matrix()
    landmarks, local = synthetic_face(matrix)
    pose = estimate_cap_binding_pose(landmarks, matrix, camera_projection())

    assert pose is not None
    width = pose.face_width_cm
    source_center = (local[127] + local[356]) * 0.5
    expected_local_root = np.array(
        (0.0, source_center[1] + width * 0.68, source_center[2] - width * 0.80)
    )
    expected_camera = matrix[:3, :3] @ expected_local_root + matrix[:3, 3]
    np.testing.assert_allclose(pose.position_cm, expected_camera, atol=1e-5)


@pytest.mark.parametrize(
    "yaw,pitch,roll,scale",
    [(25, 0, 0, 1.0), (-32, 12, 0, 1.1), (8, -24, 15, 0.92)],
)
def test_cap_pose_follows_head_rotation_and_scale(yaw, pitch, roll, scale):
    matrix = facial_matrix(yaw=yaw, pitch=pitch, roll=roll, scale=scale)
    landmarks, _ = synthetic_face(matrix)
    pose = estimate_cap_binding_pose(landmarks, matrix, camera_projection())

    assert pose is not None
    source_rotation = matrix[:3, :3] / scale
    np.testing.assert_allclose(pose.rotation, source_rotation, atol=1e-5)
    assert pose.scale_scene_units == pytest.approx(
        pose.face_width_cm * scale * 1.62 / CAP_MODEL_WIDTH_M
    )


def test_cap_binding_rejects_missing_or_invalid_face_data():
    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)

    assert estimate_cap_binding_pose(None, matrix, camera_projection()) is None
    assert estimate_cap_binding_pose(landmarks[:300], matrix, camera_projection()) is None


def test_cap_config_rejects_non_positive_or_non_finite_ratios():
    with pytest.raises(ValueError):
        CapBindingConfig(target_width_ratio=0.0)
    with pytest.raises(ValueError):
        CapBindingConfig(root_lift_ratio=float("nan"))


def test_cap_fit_uses_live_camera_comparison_defaults():
    config = CapBindingConfig()
    assert config.target_width_ratio == pytest.approx(1.62)
    assert config.root_lift_ratio == pytest.approx(0.68)
    assert config.root_rearward_ratio == pytest.approx(0.80)


def test_cap_root_stays_on_face_midline_when_temple_midpoint_drifts():
    from iris.vision.head_binding import HeadAnchor, build_head_binding

    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)
    landmarks[127, 0] += 0.025
    landmarks[356, 0] += 0.025

    head = build_head_binding(landmarks, matrix, camera_projection())
    pose = estimate_cap_binding_pose(landmarks, matrix, camera_projection())

    assert head is not None
    assert pose is not None
    temple_midpoint = head.anchor(HeadAnchor.HEAD_CENTER, space="local")
    assert abs(temple_midpoint[0]) > 0.5
    centered_root = np.array(
        (0.0, temple_midpoint[1] + pose.face_width_cm * 0.68,
         temple_midpoint[2] - pose.face_width_cm * 0.80)
    )
    expected_camera = head.rotation @ (centered_root * head.uniform_scale) + head.translation
    np.testing.assert_allclose(pose.position_cm, expected_camera, atol=1e-5)
