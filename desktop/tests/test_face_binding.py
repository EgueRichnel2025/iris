import numpy as np
import pytest

from iris.vision.face_binding import FaceAnchor, build_face_binding


def test_binding_exposes_named_eye_and_head_anchors():
    matrix = np.eye(4)
    matrix[:3, 3] = (1.0, 2.0, -40.0)

    binding = build_face_binding(matrix)

    np.testing.assert_allclose(binding.anchor(FaceAnchor.EYE_MIDPOINT), [1.0, 4.624618, -36.534337], atol=1e-6)
    np.testing.assert_allclose(binding.anchor(FaceAnchor.NOSE_BRIDGE), [1.0, 4.473255, -34.211373], atol=1e-6)
    np.testing.assert_allclose(binding.anchor(FaceAnchor.LEFT_TEMPLE), [-6.664182, 2.673132, -42.435867], atol=1e-6)
    assert binding.uniform_scale == pytest.approx(1.0)


def test_binding_transforms_anchors_with_head_rotation_and_scale():
    angle = np.deg2rad(35.0)
    rotation = np.array([
        [np.cos(angle), 0.0, np.sin(angle)],
        [0.0, 1.0, 0.0],
        [-np.sin(angle), 0.0, np.cos(angle)],
    ])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation * 1.2
    matrix[:3, 3] = (2.0, -1.0, -50.0)

    binding = build_face_binding(matrix)
    expected = (matrix @ np.array([3.1511455, 2.624618, 3.465663, 1.0]))[:3]

    np.testing.assert_allclose(binding.anchor(FaceAnchor.RIGHT_EYE), expected, atol=1e-6)
    np.testing.assert_allclose(binding.rotation, rotation, atol=1e-6)
    assert binding.uniform_scale == pytest.approx(1.2)


def test_binding_keeps_live_face_mesh_without_mutating_input():
    matrix = np.eye(4)
    landmarks = np.zeros((478, 3), dtype=np.float32)
    landmarks[10] = [0.5, 0.2, -0.1]

    binding = build_face_binding(matrix, landmarks)

    assert binding.mesh_vertices.shape == (478, 3)
    np.testing.assert_array_equal(binding.mesh_vertices[10], landmarks[10])
    landmarks[10] = 1.0
    np.testing.assert_allclose(binding.mesh_vertices[10], [0.5, 0.2, -0.1], atol=1e-7)


@pytest.mark.parametrize("matrix", [
    np.zeros((4, 4)),
    np.full((4, 4), np.nan),
    np.diag([1.0, 1.0, 0.0, 1.0]),
])
def test_binding_rejects_invalid_transform(matrix):
    with pytest.raises(ValueError):
        build_face_binding(matrix)


def test_binding_rejects_invalid_mesh():
    with pytest.raises(ValueError):
        build_face_binding(np.eye(4), np.zeros((100, 3)))
    landmarks = np.zeros((478, 3))
    landmarks[4, 0] = np.inf
    with pytest.raises(ValueError):
        build_face_binding(np.eye(4), landmarks)


def test_binding_rejects_non_similarity_transform():
    matrix = np.eye(4)
    matrix[0, 0] = 1.5
    with pytest.raises(ValueError, match="similarity"):
        build_face_binding(matrix)
