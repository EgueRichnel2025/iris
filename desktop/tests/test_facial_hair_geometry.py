import numpy as np
import pytest

from iris.vision.facial_hair_geometry import estimate_facial_hair_anchors


def face_landmarks():
    points = np.full((478, 3), 0.5, dtype=np.float32)
    points[61, :2] = (0.40, 0.67)
    points[291, :2] = (0.60, 0.67)
    points[17, :2] = (0.50, 0.705)
    points[152, :2] = (0.50, 0.92)
    points[146, :2] = (0.42, 0.69)
    points[91, :2] = (0.45, 0.70)
    points[181, :2] = (0.48, 0.705)
    points[84, :2] = (0.50, 0.705)
    points[314, :2] = (0.54, 0.705)
    points[405, :2] = (0.57, 0.70)
    points[321, :2] = (0.60, 0.69)
    points[375, :2] = (0.62, 0.67)
    points[185, :2] = (0.42, 0.65)
    points[40, :2] = (0.44, 0.642)
    points[39, :2] = (0.46, 0.64)
    points[37, :2] = (0.48, 0.638)
    points[0, :2] = (0.50, 0.638)
    points[267, :2] = (0.52, 0.638)
    points[269, :2] = (0.54, 0.64)
    points[270, :2] = (0.56, 0.642)
    points[409, :2] = (0.58, 0.65)
    return points


def test_moustache_and_goatee_have_independent_face_anchors():
    anchors = estimate_facial_hair_anchors(face_landmarks(), 320, 240)

    assert anchors.moustache.shape == (4, 2)
    assert anchors.goatee.shape == (4, 2)
    assert anchors.mouth_outline.shape == (11, 2)
    assert anchors.mouth_width == pytest.approx(64.0)
    assert np.isfinite(anchors.moustache).all()
    assert np.isfinite(anchors.goatee).all()


def test_moustache_is_anchored_above_the_upper_lip():
    anchors = estimate_facial_hair_anchors(face_landmarks(), 320, 240)

    top_edge_y = anchors.moustache[:2, 1].mean()
    bottom_edge_y = anchors.moustache[2:, 1].mean()

    assert top_edge_y < bottom_edge_y
    assert bottom_edge_y < 0.68 * 240


def test_goatee_starts_below_the_lips_and_ends_at_the_chin():
    landmarks = face_landmarks()
    anchors = estimate_facial_hair_anchors(landmarks, 320, 240)

    lower_lip_y = landmarks[17, 1] * 240
    chin_y = landmarks[152, 1] * 240
    top_edge_y = anchors.goatee[:2, 1].mean()
    bottom_edge_y = anchors.goatee[2:, 1].mean()

    assert top_edge_y > lower_lip_y
    assert bottom_edge_y > top_edge_y
    assert bottom_edge_y <= chin_y + 1.0


def test_goatee_is_narrower_than_the_mouth_and_does_not_follow_the_jaw():
    anchors = estimate_facial_hair_anchors(face_landmarks(), 320, 240)

    goatee_top_width = float(
        np.linalg.norm(anchors.goatee[1] - anchors.goatee[0])
    )
    goatee_bottom_width = float(
        np.linalg.norm(anchors.goatee[2] - anchors.goatee[3])
    )

    assert goatee_top_width < anchors.mouth_width
    assert goatee_bottom_width < goatee_top_width
    assert anchors.goatee[:, 0].min() > 0.35 * 320
    assert anchors.goatee[:, 0].max() < 0.65 * 320


def test_invalid_landmarks_and_degenerate_mouth_are_rejected():
    with pytest.raises(ValueError, match="455"):
        estimate_facial_hair_anchors(np.zeros((400, 3)), 320, 240)

    points = face_landmarks()
    points[291, :2] = points[61, :2]
    with pytest.raises(ValueError, match="mouth landmarks"):
        estimate_facial_hair_anchors(points, 320, 240)
