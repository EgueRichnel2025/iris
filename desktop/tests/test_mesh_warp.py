import numpy as np
import pytest

from iris.vision.face_mesh import build_face_mesh_topology
from iris.vision.mesh_warp import warp_face_mesh


def reference_landmarks():
    return np.asarray(
        [
            (x, y, 0.0)
            for y in (0.2, 0.35, 0.5, 0.65, 0.8)
            for x in (0.2, 0.35, 0.5, 0.65, 0.8)
        ],
        dtype=np.float32,
    )


def test_identity_mesh_warp_preserves_the_entire_frame():
    frame = np.random.default_rng(7).integers(
        0, 256, size=(100, 100, 3), dtype=np.uint8
    )
    landmarks = reference_landmarks()
    topology = build_face_mesh_topology(landmarks, (100, 100))
    mesh = topology.project(landmarks, (100, 100))

    output = warp_face_mesh(frame, mesh, mesh)

    np.testing.assert_array_equal(output, frame)


def test_deformed_mesh_changes_face_region_and_preserves_outside_pixels():
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    frame[:, :, 0] = np.arange(100, dtype=np.uint8)[None, :]
    frame[:, :, 1] = np.arange(100, dtype=np.uint8)[:, None]
    frame[:, :, 2] = 120
    landmarks = reference_landmarks()
    topology = build_face_mesh_topology(landmarks, (100, 100))
    source_mesh = topology.project(landmarks, (100, 100))

    moved = landmarks.copy()
    moved[12, 0] += 0.08
    moved[12, 1] -= 0.05
    target_mesh = topology.project(moved, (100, 100))

    output = warp_face_mesh(frame, source_mesh, target_mesh)

    assert output.shape == frame.shape
    assert output.dtype == np.uint8
    assert np.any(output[20:80, 20:80] != frame[20:80, 20:80])
    np.testing.assert_array_equal(output[:10], frame[:10])
    np.testing.assert_array_equal(output[-10:], frame[-10:])
    np.testing.assert_array_equal(output[:, :10], frame[:, :10])
    np.testing.assert_array_equal(output[:, -10:], frame[:, -10:])


def test_triangle_mask_can_disable_warping_or_limit_it_to_a_subset():
    frame = np.random.default_rng(11).integers(
        0, 256, size=(100, 100, 3), dtype=np.uint8
    )
    landmarks = reference_landmarks()
    topology = build_face_mesh_topology(landmarks, (100, 100))
    source_mesh = topology.project(landmarks, (100, 100))
    moved = landmarks.copy()
    moved[12, 0] += 0.06
    target_mesh = topology.project(moved, (100, 100))

    disabled = warp_face_mesh(
        frame,
        source_mesh,
        target_mesh,
        triangle_mask=np.zeros(len(topology.triangles), dtype=bool),
    )
    np.testing.assert_array_equal(disabled, frame)

    with pytest.raises(ValueError, match="triangle_mask"):
        warp_face_mesh(
            frame,
            source_mesh,
            target_mesh,
            triangle_mask=np.ones(len(topology.triangles), dtype=np.uint8),
        )


def test_warp_rejects_mismatched_topologies_and_invalid_frames():
    landmarks = reference_landmarks()
    first_topology = build_face_mesh_topology(landmarks, (100, 100))
    second_points = landmarks.copy()
    second_points[12, 0] += 0.02
    second_topology = build_face_mesh_topology(second_points, (100, 100))
    first_mesh = first_topology.project(landmarks, (100, 100))
    second_mesh = second_topology.project(second_points, (100, 100))
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    with pytest.raises(ValueError, match="share one valid triangle topology"):
        warp_face_mesh(frame, first_mesh, second_mesh)

    with pytest.raises(ValueError, match="uint8"):
        warp_face_mesh(
            np.zeros((100, 100, 3), dtype=np.float32),
            first_mesh,
            first_mesh,
        )
