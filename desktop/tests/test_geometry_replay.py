from types import SimpleNamespace

import numpy as np
import pytest

from iris.qt_quick_glasses import (
    FacePoseSmoother,
    compute_glasses_hinge_positions,
    compute_smoothed_glasses_pose,
)
from iris.vision.camera_calibration import CameraProjection, CameraProjectionCalibrator
from iris.vision.geometry_replay import GeometryReplayProcessor
from iris.vision.pipeline import FaceVisionPipeline


WIDTH, HEIGHT = 640, 480
FX, FY, CX, CY = 360.0, 360.0, 320.0, 240.0
CANONICAL = {
    1: (0.0, -1.126865, 7.475604),
    33: (-4.445859, 2.663991, 3.173422),
    61: (-2.456206, -4.342621, 4.283884),
    152: (0.0, -9.403378, 4.264492),
    263: (4.445859, 2.663991, 3.173422),
    291: (2.456206, -4.342621, 4.283884),
}


def _project(point, matrix):
    camera = matrix[:3, :3] @ np.asarray(point, dtype=np.float64) + matrix[:3, 3]
    depth = -camera[2]
    return np.array(
        [
            (FX * camera[0] / depth + CX) / WIDTH,
            (CY - FY * camera[1] / depth) / HEIGHT,
            0.0,
        ],
        dtype=np.float32,
    )


def _synthetic_frame(shift_x=0.0):
    matrix = np.eye(4, dtype=np.float32)
    matrix[:3, 3] = (shift_x, -0.2 * shift_x, -50.0)
    landmarks = np.zeros((478, 3), dtype=np.float32)
    for index, point in CANONICAL.items():
        landmarks[index] = _project(point, matrix)

    # The averages of each pair are the canonical optical eye centers.
    left_eye = np.array([-3.1511455, 2.6246180, 3.4656630])
    right_eye = np.array([3.1511455, 2.6246180, 3.4656630])
    landmarks[133] = _project(2.0 * left_eye - np.asarray(CANONICAL[33]), matrix)
    landmarks[362] = _project(2.0 * right_eye - np.asarray(CANONICAL[263]), matrix)

    contour = {
        127: (-6.5, 1.1, 1.8),
        356: (6.5, 1.1, 1.8),
        234: (-7.0, -1.5, 1.2),
        454: (7.0, -1.5, 1.2),
    }
    for index, point in contour.items():
        landmarks[index] = _project(point, matrix)
    return landmarks, matrix


class _RecordedDetector:
    def __init__(self, observations):
        self.observations = iter(observations)

    def open(self):
        pass

    def close(self):
        pass

    def detect(self, _frame, timestamp_ms):
        faces, matrices = next(self.observations)
        return SimpleNamespace(
            timestamp_ms=timestamp_ms,
            faces=faces,
            facial_transformation_matrices=matrices,
        )


def _observations():
    frames = []
    for frame_id, shift in zip((0, 1, 2, 3, 5, 6, 7, 8),
                               (0.0, 0.08, 0.16, 0.24, 0.40, 0.48, 0.56, 0.64),
                               strict=True):
        landmarks, matrix = _synthetic_frame(shift)
        timestamp_ms = 1000 + frame_id * 33
        if frame_id == 5:
            frames.append((frame_id, timestamp_ms, None, None))
        else:
            frames.append((frame_id, timestamp_ms, landmarks, matrix))
    return frames


def _flatten(output):
    if output is None:
        return None
    return np.concatenate(
        (
            output.position_cm,
            output.rotation_wxyz,
            np.asarray([output.scale_scene_units]),
            output.left_temple_cm,
            output.right_temple_cm,
            np.asarray(
                [
                    output.projection.focal_x_px,
                    output.projection.focal_y_px,
                    output.projection.principal_x_px,
                    output.projection.principal_y_px,
                    output.projection.reprojection_error_px,
                ]
            ),
        )
    )


def _live_reference(frames):
    """Mirror the current CameraThread -> pipeline -> QuickView geometry path."""
    detector_items = []
    for _, _, raw, matrix in frames:
        detector_items.append(
            ((), ()) if raw is None else ((raw,), (matrix,))
        )
    pipeline = FaceVisionPipeline(_RecordedDetector(detector_items), smoother_alpha=0.65)
    calibrator = CameraProjectionCalibrator(window_size=12, min_samples=3)
    pose_smoother = FacePoseSmoother(alpha=0.35)
    current_projection = None
    results = []
    pipeline.open()
    try:
        for frame_id, timestamp_ms, raw, matrix in frames:
            result = pipeline.process(np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8), timestamp_ms)
            if not result.faces:
                calibrator.reset()
                current_projection = None
                pose = compute_smoothed_glasses_pose(None, None, None, pose_smoother)
            else:
                estimate = calibrator.update(raw, matrix, WIDTH, HEIGHT)
                if estimate is not None:
                    current_projection = estimate
                pose = (
                    None
                    if current_projection is None
                    else compute_smoothed_glasses_pose(
                        result.smoothed_faces[0], matrix, current_projection, pose_smoother
                    )
                )
            if pose is None:
                results.append(None)
                continue
            position, rotation, scale, temples = pose
            results.append(
                np.concatenate(
                    (
                        np.asarray((position.x(), position.y(), position.z()), dtype=np.float64),
                        np.asarray((rotation.scalar(), rotation.x(), rotation.y(), rotation.z()), dtype=np.float64),
                        np.asarray([scale]),
                        np.asarray((temples["left"].x(), temples["left"].y(), temples["left"].z())),
                        np.asarray((temples["right"].x(), temples["right"].y(), temples["right"].z())),
                        np.asarray(
                            [
                                current_projection.focal_x_px,
                                current_projection.focal_y_px,
                                current_projection.principal_x_px,
                                current_projection.principal_y_px,
                                current_projection.reprojection_error_px,
                            ]
                        ),
                    )
                )
            )
    finally:
        pipeline.close()
    return results


def _replay(frames):
    processor = GeometryReplayProcessor(WIDTH, HEIGHT)
    return [
        _flatten(processor.process_frame(frame_id, timestamp, raw, matrix))
        for frame_id, timestamp, raw, matrix in frames
    ]


def test_geometric_replay_matches_current_live_geometry_path_to_1e_minus_9():
    frames = _observations()
    live = _live_reference(frames)
    replay = _replay(frames)

    assert len(replay) == len(live)
    for expected, actual in zip(live, replay, strict=True):
        if expected is None:
            assert actual is None
        else:
            assert actual is not None
            np.testing.assert_allclose(actual, expected, rtol=0.0, atol=1e-9)


def test_two_geometric_replays_are_bitwise_identical():
    frames = _observations()
    first = _replay(frames)
    second = _replay(frames)

    assert len(first) == len(second)
    for a, b in zip(first, second, strict=True):
        if a is None or b is None:
            assert a is None and b is None
        else:
            assert np.array_equal(a, b)


def test_replay_accepts_frame_id_gaps_but_requires_monotonic_timestamps():
    frames = _observations()
    processor = GeometryReplayProcessor(WIDTH, HEIGHT)
    for frame_id, timestamp, raw, matrix in frames:
        processor.process_frame(frame_id, timestamp, raw, matrix)

    with pytest.raises(ValueError, match="timestamp_ms must increase"):
        processor.process_frame(9, frames[-1][1], *_synthetic_frame(0.8))


def test_glasses_hinges_do_not_depend_on_face_contour_or_estimated_ears():
    landmarks, matrix = _synthetic_frame()
    landmarks[[127, 356, 234, 454]] = np.nan
    projection = CameraProjection(FX, FY, CX, CY, WIDTH, HEIGHT, 0.1)

    pose = compute_smoothed_glasses_pose(
        landmarks, matrix, projection, FacePoseSmoother()
    )

    assert pose is not None
    position, rotation, scale, hinge_positions = pose
    expected = compute_glasses_hinge_positions(position, rotation, scale)
    for side in ("left", "right"):
        np.testing.assert_allclose(
            [hinge_positions[side].x(), hinge_positions[side].y(), hinge_positions[side].z()],
            [expected[side].x(), expected[side].y(), expected[side].z()],
            rtol=0.0,
            atol=1e-9,
        )
