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
    assert pose.scale_scene_units == pytest.approx(13.25 * 1.45 / CAP_MODEL_WIDTH_M)
    assert pose.position_cm.shape == (3,)
    assert pose.rotation.shape == (3, 3)


def test_cap_root_is_lifted_and_rearward_from_upper_face_center():
    matrix = facial_matrix()
    landmarks, local = synthetic_face(matrix)
    pose = estimate_cap_binding_pose(landmarks, matrix, camera_projection())

    assert pose is not None
    width = pose.face_width_cm
    source_center = (local[127] + local[356]) * 0.5
    expected_local_root = source_center + np.array((0.0, width * 0.82, -width * 0.72))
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
        pose.face_width_cm * scale * 1.45 / CAP_MODEL_WIDTH_M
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


def test_cap_fit_is_wider_and_seated_lower_than_the_initial_prototype():
    config = CapBindingConfig()
    assert config.target_width_ratio == pytest.approx(1.45)
    assert config.root_lift_ratio == pytest.approx(0.82)
    assert config.root_rearward_ratio == pytest.approx(0.72)
