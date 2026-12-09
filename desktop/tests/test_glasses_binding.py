import numpy as np
import pytest

from iris.vision.camera_calibration import CameraProjection
from iris.vision.glasses_binding import (
    CANONICAL_LEFT_EYE_CENTER_CM,
    CANONICAL_RIGHT_EYE_CENTER_CM,
    GLB_LENS_CENTER_SPACING_METERS,
    estimate_glasses_binding_pose,
)


def projection():
    return CameraProjection(
        focal_x_px=360.0,
        focal_y_px=360.0,
        principal_x_px=640.0,
        principal_y_px=360.0,
        frame_width=1280,
        frame_height=720,
        reprojection_error_px=1.0,
    )


def synthetic_face(matrix=None, eye_spacing_factor=1.0):
    if matrix is None:
        matrix = np.eye(4, dtype=np.float64)
        matrix[:3, 3] = (0.0, 0.0, -50.0)
    landmarks = np.zeros((478, 3), dtype=np.float64)
    p = projection()
    centers = (
        (33, 133, CANONICAL_LEFT_EYE_CENTER_CM),
        (263, 362, CANONICAL_RIGHT_EYE_CENTER_CM),
    )
    predicted = []
    for a, b, canonical in centers:
        point = matrix @ np.append(canonical, 1.0)
        depth = -point[2]
        u = p.focal_x_px * point[0] / depth + p.principal_x_px
        v = p.principal_y_px - p.focal_y_px * point[1] / depth
        predicted.append(np.array([u, v], dtype=np.float64))
    midpoint = (predicted[0] + predicted[1]) / 2.0
    predicted = [midpoint + (point - midpoint) * eye_spacing_factor for point in predicted]
    for (a, b, _), center in zip(centers, predicted, strict=True):
        normalized = center / np.array([p.frame_width, p.frame_height])
        landmarks[a, :2] = normalized
        landmarks[b, :2] = normalized
    return landmarks, matrix


def test_canonical_face_binding_fits_lens_centers_to_the_two_eye_centers():
    landmarks, matrix = synthetic_face()

    pose = estimate_glasses_binding_pose(landmarks, matrix, projection())

    assert pose is not None
    assert pose.eye_spacing_cm == pytest.approx(6.302291, abs=1e-5)
    assert pose.scale_scene_units == pytest.approx(
        6.302291 / GLB_LENS_CENTER_SPACING_METERS, abs=1e-4
    )
    assert pose.scale_scene_units == pytest.approx(88.76, abs=0.1)
    np.testing.assert_allclose(pose.position_cm[:2], [0.0, 0.5846], atol=0.01)


def test_binding_scale_adapts_to_different_interpupillary_distance():
    landmarks, matrix = synthetic_face(eye_spacing_factor=1.08)

    pose = estimate_glasses_binding_pose(landmarks, matrix, projection())

    assert pose is not None
    assert pose.eye_spacing_cm == pytest.approx(6.302291 * 1.08, abs=1e-4)
    assert pose.scale_scene_units > 95.0


@pytest.mark.parametrize("yaw,pitch,roll", [(25, 0, 0), (-30, 10, 0), (0, -20, 12)])
def test_binding_follows_combined_head_rotations(yaw, pitch, roll):
    y, p, r = np.deg2rad([yaw, pitch, roll])
    rz = np.array([[np.cos(r), -np.sin(r), 0], [np.sin(r), np.cos(r), 0], [0, 0, 1]])
    ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    rx = np.array([[1, 0, 0], [0, np.cos(p), -np.sin(p)], [0, np.sin(p), np.cos(p)]])
    matrix = np.eye(4)
    matrix[:3, :3] = rz @ ry @ rx
    matrix[:3, 3] = (2.0, -1.0, -48.0)
    landmarks, _ = synthetic_face(matrix)

    pose = estimate_glasses_binding_pose(landmarks, matrix, projection())

    assert pose is not None
    assert np.linalg.det(pose.rotation) == pytest.approx(1.0, abs=1e-6)
    np.testing.assert_allclose(pose.rotation.T @ pose.rotation, np.eye(3), atol=1e-6)
    assert pose.scale_scene_units == pytest.approx(88.76, abs=0.1)


def test_binding_rejects_missing_or_invalid_eye_landmarks():
    landmarks, matrix = synthetic_face()
    landmarks[[33, 133, 263, 362], :2] = np.nan
    assert estimate_glasses_binding_pose(landmarks, matrix, projection()) is None
    assert estimate_glasses_binding_pose(np.zeros((10, 3)), matrix, projection()) is None
    assert estimate_glasses_binding_pose(np.zeros((478, 3)), np.zeros((4, 4)), projection()) is None



@pytest.mark.parametrize("eye_spacing_factor", [0.82, 1.0, 1.18])
def test_glasses_model_scale_is_derived_per_faces_measured_eye_spacing(eye_spacing_factor):
    landmarks, matrix = synthetic_face(eye_spacing_factor=eye_spacing_factor)

    pose = estimate_glasses_binding_pose(landmarks, matrix, projection())

    assert pose is not None
    assert pose.eye_spacing_cm == pytest.approx(
        6.302291 * eye_spacing_factor, abs=1e-4
    )
    assert pose.scale_scene_units == pytest.approx(
        88.76 * eye_spacing_factor, abs=0.15
    )
