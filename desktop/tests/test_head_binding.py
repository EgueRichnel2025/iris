import numpy as np
import pytest

from iris.vision.camera_calibration import CameraProjection
from iris.vision.head_binding import (
    HeadAnchor,
    HeadBindingConfig,
    build_head_binding,
)


def camera_projection():
    return CameraProjection(
        focal_x_px=820.0,
        focal_y_px=810.0,
        principal_x_px=640.0,
        principal_y_px=360.0,
        frame_width=1280,
        frame_height=720,
        reprojection_error_px=0.4,
    )


def rotation_matrix(yaw=0.0, pitch=0.0, roll=0.0):
    y, p, r = np.deg2rad([yaw, pitch, roll])
    rz = np.array([
        [np.cos(r), -np.sin(r), 0.0],
        [np.sin(r), np.cos(r), 0.0],
        [0.0, 0.0, 1.0],
    ])
    ry = np.array([
        [np.cos(y), 0.0, np.sin(y)],
        [0.0, 1.0, 0.0],
        [-np.sin(y), 0.0, np.cos(y)],
    ])
    rx = np.array([
        [1.0, 0.0, 0.0],
        [0.0, np.cos(p), -np.sin(p)],
        [0.0, np.sin(p), np.cos(p)],
    ])
    return rz @ ry @ rx


def synthetic_face(matrix):
    projection = camera_projection()
    landmarks = np.zeros((478, 3), dtype=np.float64)
    local_points = {
        127: np.array([-6.5, 1.1, 1.8]),
        356: np.array([6.5, 1.1, 1.8]),
        234: np.array([-7.0, -1.5, 1.2]),
        454: np.array([7.0, -1.5, 1.2]),
    }
    origin_depth = -float(matrix[2, 3])
    for landmark_id, local in local_points.items():
        camera_point = matrix[:3, :3] @ local + matrix[:3, 3]
        depth = -float(camera_point[2])
        x_px = (
            projection.focal_x_px * camera_point[0] / depth
            + projection.principal_x_px
        )
        y_px = (
            projection.principal_y_px
            - projection.focal_y_px * camera_point[1] / depth
        )
        z_normalized = (
            (matrix[2, 3] - camera_point[2])
            * projection.focal_x_px
            / (origin_depth * projection.frame_width)
        )
        landmarks[landmark_id] = (
            x_px / projection.frame_width,
            y_px / projection.frame_height,
            z_normalized,
        )
    return landmarks, local_points


def facial_matrix(yaw=0.0, pitch=0.0, roll=0.0, scale=1.0):
    matrix = np.eye(4, dtype=np.float64)
    matrix[:3, :3] = rotation_matrix(yaw, pitch, roll) * scale
    matrix[:3, 3] = (2.0, -1.0, -55.0)
    return matrix


def test_head_binding_uses_observed_temples_and_cheeks():
    matrix = facial_matrix()
    landmarks, expected = synthetic_face(matrix)

    binding = build_head_binding(landmarks, matrix, camera_projection())

    assert binding is not None
    np.testing.assert_allclose(
        binding.anchor(HeadAnchor.LEFT_TEMPLE, space="local"),
        expected[127],
        atol=1e-5,
    )
    np.testing.assert_allclose(
        binding.anchor(HeadAnchor.RIGHT_TEMPLE, space="local"),
        expected[356],
        atol=1e-5,
    )
    np.testing.assert_allclose(
        binding.anchor(HeadAnchor.LEFT_CHEEK, space="local"),
        expected[234],
        atol=1e-5,
    )
    np.testing.assert_allclose(
        binding.anchor(HeadAnchor.RIGHT_CHEEK, space="local"),
        expected[454],
        atol=1e-5,
    )
    assert binding.face_width_cm == pytest.approx(13.25, abs=1e-5)


def test_ear_roots_are_explicitly_estimated_from_live_temples():
    matrix = facial_matrix()
    landmarks, expected = synthetic_face(matrix)

    binding = build_head_binding(landmarks, matrix, camera_projection())

    assert binding is not None
    width = binding.face_width_cm
    left_temple = binding.anchor(HeadAnchor.LEFT_TEMPLE, space="local")
    left_ear = binding.anchor(HeadAnchor.LEFT_EAR_ROOT_ESTIMATE, space="local")
    np.testing.assert_allclose(
        left_ear - left_temple,
        [-width * 0.07, -width * 0.035, -width * 0.16],
        atol=1e-6,
    )
    assert HeadAnchor.LEFT_EAR_ROOT_ESTIMATE.value.endswith("_estimate")
    assert HeadAnchor.RIGHT_EAR_ROOT_ESTIMATE in binding.anchors_local_cm
    assert HeadAnchor.BACK_OF_HEAD_ESTIMATE in binding.anchors_camera_cm


@pytest.mark.parametrize(
    "yaw,pitch,roll,scale",
    [(25, 0, 0, 1.0), (-32, 12, 0, 1.1), (8, -24, 15, 0.92)],
)
def test_head_anchors_follow_combined_rotation_and_scale(yaw, pitch, roll, scale):
    matrix = facial_matrix(yaw, pitch, roll, scale)
    landmarks, _ = synthetic_face(matrix)

    binding = build_head_binding(landmarks, matrix, camera_projection())

    assert binding is not None
    local = binding.anchor(HeadAnchor.RIGHT_EAR_ROOT_ESTIMATE, space="local")
    expected_camera = matrix[:3, :3] @ local + matrix[:3, 3]
    np.testing.assert_allclose(
        binding.anchor(HeadAnchor.RIGHT_EAR_ROOT_ESTIMATE),
        expected_camera,
        atol=1e-5,
    )
    assert np.linalg.det(binding.rotation) == pytest.approx(1.0, abs=1e-6)
    assert binding.uniform_scale == pytest.approx(scale, abs=1e-6)


def test_head_binding_returns_independent_anchor_copies():
    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)
    binding = build_head_binding(landmarks, matrix, camera_projection())

    point = binding.anchor(HeadAnchor.LEFT_TEMPLE)
    point[:] = 999.0

    assert not np.all(binding.anchor(HeadAnchor.LEFT_TEMPLE) == 999.0)


def test_head_binding_rejects_missing_or_non_finite_side_landmarks():
    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)

    assert build_head_binding(landmarks[:300], matrix, camera_projection()) is None
    landmarks[127, 0] = np.nan
    assert build_head_binding(landmarks, matrix, camera_projection()) is None


def test_head_binding_rejects_invalid_projection_and_face_width():
    matrix = facial_matrix()
    landmarks, _ = synthetic_face(matrix)
    invalid_projection = CameraProjection(
        focal_x_px=0.0,
        focal_y_px=810.0,
        principal_x_px=640.0,
        principal_y_px=360.0,
        frame_width=1280,
        frame_height=720,
        reprojection_error_px=0.4,
    )
    assert build_head_binding(landmarks, matrix, invalid_projection) is None

    narrow = landmarks.copy()
    narrow[127, 0] = narrow[356, 0]
    narrow[234, 0] = narrow[454, 0]
    assert build_head_binding(narrow, matrix, camera_projection()) is None


def test_head_binding_config_rejects_negative_offsets():
    with pytest.raises(ValueError):
        HeadBindingConfig(ear_outset_ratio=-0.1)
