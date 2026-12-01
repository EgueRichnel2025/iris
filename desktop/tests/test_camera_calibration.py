import numpy as np
import pytest

from iris.vision.camera_calibration import (
    CameraProjectionCalibrator,
    estimate_camera_projection,
)


CANONICAL = np.array(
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
IDS = (1, 33, 61, 152, 263, 291)


def synthetic_landmarks(fx=360.0, fy=360.0, cx=320.0, cy=240.0):
    matrix = np.eye(4, dtype=np.float64)
    matrix[:3, 3] = (0.0, 0.0, -50.0)
    camera_points = (matrix[:3, :3] @ CANONICAL.T).T + matrix[:3, 3]
    depth = -camera_points[:, 2]
    pixels_x = fx * camera_points[:, 0] / depth + cx
    pixels_y = -fy * camera_points[:, 1] / depth + cy
    landmarks = np.zeros((478, 3), dtype=np.float32)
    for index, x, y in zip(IDS, pixels_x, pixels_y):
        landmarks[index, :2] = (x / 640.0, y / 480.0)
    return landmarks, matrix


def test_estimates_focal_lengths_and_principal_point_from_face_pose():
    landmarks, matrix = synthetic_landmarks()

    projection = estimate_camera_projection(landmarks, matrix, 640, 480)

    assert projection is not None
    assert projection.focal_x_px == pytest.approx(360.0, abs=1e-3)
    assert projection.focal_y_px == pytest.approx(360.0, abs=1e-3)
    assert projection.principal_x_px == pytest.approx(320.0, abs=1e-3)
    assert projection.principal_y_px == pytest.approx(240.0, abs=1e-3)
    assert projection.vertical_fov_degrees == pytest.approx(67.3801, abs=1e-3)
    assert projection.reprojection_error_px < 1e-3


def test_projection_estimate_rejects_invalid_matrix_or_bad_landmarks():
    landmarks, matrix = synthetic_landmarks()
    assert estimate_camera_projection(landmarks, np.zeros((4, 4)), 640, 480) is None
    assert estimate_camera_projection(landmarks[:10], matrix, 640, 480) is None


def test_projection_calibrator_waits_for_three_samples_then_returns_median():
    landmarks, matrix = synthetic_landmarks()
    calibrator = CameraProjectionCalibrator(window_size=5, min_samples=3)

    assert calibrator.update(landmarks, matrix, 640, 480) is None
    assert calibrator.update(landmarks, matrix, 640, 480) is None
    projection = calibrator.update(landmarks, matrix, 640, 480)

    assert projection is not None
    assert projection.vertical_fov_degrees == pytest.approx(67.3801, abs=1e-3)
    calibrator.reset()
    assert calibrator.update(landmarks, matrix, 640, 480) is None
