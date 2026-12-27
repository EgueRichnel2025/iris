import numpy as np
import pytest

from iris.vision.facial_hair_geometry import estimate_facial_hair_anchors


def face_landmarks():
    points = np.full((478, 3), 0.5, dtype=np.float32)

    # Nose base: alar wings and subnasale.
    points[98, :2] = (0.43, 0.50)
    points[97, :2] = (0.46, 0.495)
    points[2, :2] = (0.50, 0.49)
    points[326, :2] = (0.54, 0.495)
    points[327, :2] = (0.57, 0.50)

    # Upper-lip vermilion contour, ordered from left to right.
    upper_lip = {
        185: (0.42, 0.65), 40: (0.44, 0.642), 39: (0.46, 0.64),
        37: (0.48, 0.638), 0: (0.50, 0.638), 267: (0.52, 0.638),
        269: (0.54, 0.64), 270: (0.56, 0.642), 409: (0.58, 0.65),
    }

    # Outer lower-lip contour.
    lower_lip = {
        91: (0.43, 0.70), 181: (0.46, 0.715), 84: (0.48, 0.725),
        17: (0.50, 0.73), 314: (0.52, 0.725), 405: (0.54, 0.715),
        321: (0.57, 0.70),
    }

    # Chin contour and mouth corners.
    chin = {
        149: (0.42, 0.86), 148: (0.47, 0.89), 152: (0.50, 0.92),
        377: (0.53, 0.89), 378: (0.58, 0.86),
    }
    mouth_outline = {
        61: (0.40, 0.67), 146: (0.42, 0.69),
        375: (0.58, 0.69), 291: (0.60, 0.67),
    }
    for index, position in {
        **upper_lip, **lower_lip, **chin, **mouth_outline,
    }.items():
        points[index, :2] = position
    return points


def test_moustache_and_goatee_use_independent_measured_contours():
    points = face_landmarks()
    anchors = estimate_facial_hair_anchors(points, 320, 240)

    assert anchors.moustache_top.shape == (9, 2)
    assert anchors.moustache_bottom.shape == (9, 2)
    assert anchors.goatee_top.shape == (5, 2)
    assert anchors.goatee_bottom.shape == (5, 2)
    assert anchors.mouth_outline.shape == (20, 2)
    assert anchors.mouth_width == pytest.approx(64.0)
    assert anchors.nose_to_upper_lip > 20
    assert anchors.lower_lip_to_chin > 35
    assert np.isfinite(anchors.moustache).all()
    assert np.isfinite(anchors.goatee).all()
    expected_mouth = points[list((61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146)), :2] * (320, 240)
    assert np.allclose(anchors.mouth_outline, expected_mouth, atol=1.0)


def test_moustache_boundaries_match_the_nose_base_and_upper_lip():
    points = face_landmarks()
    anchors = estimate_facial_hair_anchors(points, 320, 240)

    nose_base = points[[98, 97, 2, 326, 327], :2] * (320, 240)
    upper_lip = points[[185, 40, 39, 37, 0, 267, 269, 270, 409], :2] * (320, 240)

    assert np.allclose(anchors.moustache_top[4], nose_base[2], atol=1.5)
    assert np.allclose(anchors.moustache_bottom, upper_lip, atol=1.5)
    assert np.all(
        anchors.moustache_top[:, 1] < anchors.moustache_bottom[:, 1]
    )


def test_goatee_boundaries_match_lower_lip_and_actual_chin_curve():
    points = face_landmarks()
    anchors = estimate_facial_hair_anchors(points, 320, 240)

    lower_lip = points[[181, 84, 17, 314, 405], :2] * (320, 240)
    chin = points[[149, 148, 152, 377, 378], :2] * (320, 240)
    extension_weights = np.asarray((0.20, 0.78, 1.0, 0.78, 0.20), dtype=np.float32)
    expected_bottom = chin + np.column_stack((
        np.zeros(5, dtype=np.float32),
        extension_weights * anchors.lower_lip_to_chin * 0.40,
    ))

    lower_lip_center = points[17, :2] * (320, 240)
    expected_top = lower_lip.copy()
    expected_top[:, 1] = (
        lower_lip_center[1]
        + (lower_lip[:, 1] - lower_lip_center[1]) * 0.35
        + anchors.lower_lip_to_chin * 0.06
    )

    assert np.allclose(anchors.goatee_top, expected_top, atol=1.5)
    assert np.allclose(anchors.goatee_bottom, expected_bottom, atol=1.5)
    assert anchors.goatee_bottom.shape == (5, 2)
    assert anchors.goatee_bottom[2, 1] > chin[2, 1] + 10


def test_face_measurements_change_with_real_nose_lip_and_chin_geometry():
    original = face_landmarks()
    original_anchors = estimate_facial_hair_anchors(original, 320, 240)

    longer_philtrum = original.copy()
    longer_philtrum[[98, 2, 327], 1] -= 0.04
    longer_anchors = estimate_facial_hair_anchors(longer_philtrum, 320, 240)

    longer_chin = original.copy()
    longer_chin[[176, 148, 152, 377, 400], 1] += 0.05
    chin_anchors = estimate_facial_hair_anchors(longer_chin, 320, 240)

    assert longer_anchors.nose_to_upper_lip > original_anchors.nose_to_upper_lip
    assert longer_anchors.moustache_top[:, 1].mean() < original_anchors.moustache_top[:, 1].mean()
    assert chin_anchors.lower_lip_to_chin > original_anchors.lower_lip_to_chin
    assert chin_anchors.goatee_bottom[:, 1].mean() > original_anchors.goatee_bottom[:, 1].mean()


def test_goatee_width_comes_from_chin_contour_not_mouth_width():
    points = face_landmarks()
    anchors = estimate_facial_hair_anchors(points, 320, 240)
    top_width = float(np.linalg.norm(anchors.goatee_top[-1] - anchors.goatee_top[0]))
    chin_width = float(np.linalg.norm(anchors.goatee_bottom[-1] - anchors.goatee_bottom[0]))

    assert top_width < anchors.mouth_width
    assert chin_width < anchors.mouth_width
    assert np.allclose(
        anchors.goatee_bottom,
        points[[149, 148, 152, 377, 378], :2] * (320, 240)
        + np.column_stack((
            np.zeros(5, dtype=np.float32),
            np.asarray((0.20, 0.78, 1.0, 0.78, 0.20), dtype=np.float32)
            * anchors.lower_lip_to_chin * 0.40,
        )),
        atol=1.5,
    )


def test_rotated_face_contours_keep_their_alignment():
    points = face_landmarks()
    origin = np.asarray((0.5, 0.70), dtype=np.float32)
    angle = np.deg2rad(18.0)
    rotation = np.asarray(
        ((np.cos(angle), -np.sin(angle)), (np.sin(angle), np.cos(angle))),
        dtype=np.float32,
    )
    for index in (
        98, 97, 2, 326, 327, 185, 40, 39, 37, 0, 267, 269, 270, 409,
        91, 181, 84, 17, 314, 405, 321, 149, 148, 152, 377, 378,
        61, 146, 375, 291,
    ):
        points[index, :2] = (points[index, :2] - origin) @ rotation.T + origin

    anchors = estimate_facial_hair_anchors(points, 320, 240)
    assert np.isfinite(anchors.moustache).all()
    assert np.isfinite(anchors.goatee).all()
    assert anchors.moustache.shape[0] == 18
    assert anchors.goatee.shape[0] == 10


def test_invalid_landmarks_and_degenerate_mouth_are_rejected():
    with pytest.raises(ValueError, match="455"):
        estimate_facial_hair_anchors(np.zeros((400, 3)), 320, 240)

    points = face_landmarks()
    points[291, :2] = points[61, :2]
    with pytest.raises(ValueError, match="mouth landmarks"):
        estimate_facial_hair_anchors(points, 320, 240)
