import numpy as np
import pytest

from iris.vision.face_mesh import build_face_mesh_topology


def reference_landmarks():
    return np.asarray(
        [
            (x, y, 0.0)
            for y in (0.15, 0.35, 0.55, 0.75, 0.9)
            for x in (0.15, 0.32, 0.5, 0.68, 0.85)
        ],
        dtype=np.float32,
    )


def test_builds_a_non_degenerate_reusable_triangle_topology():
    landmarks = reference_landmarks()
    topology = build_face_mesh_topology(landmarks, (320, 240))

    assert topology.landmark_count == len(landmarks)
    assert topology.triangles.ndim == 2
    assert topology.triangles.shape[1] == 3
    assert len(topology.triangles) >= 20
    assert np.all(topology.triangles >= 0)
    assert np.all(topology.triangles < len(landmarks))
    assert not topology.triangles.flags.writeable

    mesh = topology.project(landmarks, (320, 240))
    assert mesh.vertices.shape == (len(landmarks), 2)
    assert mesh.triangles is topology.triangles
    np.testing.assert_allclose(
        mesh.vertices[0],
        (landmarks[0, 0] * 320, landmarks[0, 1] * 240),
    )

    areas = []
    for i, j, k in mesh.triangles:
        a, b, c = mesh.vertices[[i, j, k]]
        areas.append(
            (b[0] - a[0]) * (c[1] - a[1])
            - (b[1] - a[1]) * (c[0] - a[0])
        )
    assert np.all(np.asarray(areas) > 0.0)


def test_projection_keeps_topology_when_landmarks_move():
    reference = reference_landmarks()
    topology = build_face_mesh_topology(reference, (320, 240))
    moved = reference.copy()
    moved[:, 0] = np.clip(moved[:, 0] + 0.025, 0.0, 1.0)
    moved[:, 1] = np.clip(moved[:, 1] - 0.01, 0.0, 1.0)

    first = topology.project(reference, (320, 240))
    second = topology.project(moved, (320, 240))

    np.testing.assert_array_equal(first.triangles, second.triangles)
    assert not np.array_equal(first.vertices, second.vertices)


def test_topology_rejects_invalid_or_non_triangulable_landmarks():
    with pytest.raises(ValueError, match="finite numeric"):
        build_face_mesh_topology(np.zeros((2, 3), dtype=np.float32), (320, 240))

    with pytest.raises(ValueError, match="positive"):
        build_face_mesh_topology(reference_landmarks(), (0, 240))

    collinear = np.asarray(
        [(0.1, 0.5), (0.3, 0.5), (0.5, 0.5), (0.7, 0.5)],
        dtype=np.float32,
    )
    with pytest.raises(ValueError, match="triangular mesh|usable triangular mesh"):
        build_face_mesh_topology(collinear, (320, 240))


def test_duplicate_landmarks_do_not_create_degenerate_triangles():
    landmarks = reference_landmarks()
    landmarks[1] = landmarks[0]
    topology = build_face_mesh_topology(landmarks, (320, 240))

    assert topology.landmark_count == len(landmarks)
    assert np.all(topology.triangles < len(landmarks))
    assert all(len(set(map(int, triangle))) == 3 for triangle in topology.triangles)
