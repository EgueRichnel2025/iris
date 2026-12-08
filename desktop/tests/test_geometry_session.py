import json
from dataclasses import replace

import numpy as np
import pytest

from iris.vision.camera_calibration import CameraProjection
from iris.vision.geometry_replay import GeometryReplayOutput
from iris.vision.geometry_session import (
    GeometrySessionRecorder,
    _reference_vector,
    compare_geometry_session,
    load_geometry_session,
    replay_geometry_session,
)


def _sample_reference(frame_id=0, timestamp_ms=1000):
    return GeometryReplayOutput(
        frame_id=frame_id,
        timestamp_ms=timestamp_ms,
        position_cm=np.asarray([1.125, -2.25, 3.5], dtype=np.float64),
        rotation_wxyz=np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float64),
        scale_scene_units=82.125,
        left_temple_cm=np.asarray([-4.0, 2.0, 30.0], dtype=np.float64),
        right_temple_cm=np.asarray([4.0, 2.0, 30.0], dtype=np.float64),
        projection=CameraProjection(360.0, 361.0, 320.0, 240.0, 640, 480, 0.125),
    )


def _recorder(**kwargs):
    return GeometrySessionRecorder(
        640,
        480,
        metadata={
            "camera": {"backend": "test", "requested_width": 1280, "requested_height": 720},
            "mediapipe": {
                "running_mode": "VIDEO",
                "num_faces": 1,
                "min_detection_confidence": 0.5,
                "min_presence_confidence": 0.5,
                "min_tracking_confidence": 0.5,
                "output_facial_transformation_matrixes": True,
                "delegate": "CPU",
            },
            "preprocessing": ["cv2.flip(horizontal)", "BGR uint8 -> RGB contiguous -> mp.Image(SRGB)"],
        },
        session_id="test-session",
        **kwargs,
    )


def test_session_roundtrip_preserves_raw_float32_and_reference_float64(tmp_path):
    recorder = _recorder()
    raw = np.linspace(0.0, 1.0, 478 * 3, dtype=np.float32).reshape(478, 3)
    matrix = np.eye(4, dtype=np.float32)
    recorder.add_frame(
        10, 1000, raw, matrix,
        t_capture_ns=10_000,
        t_inference_done_ns=12_500,
        reference=_sample_reference(10, 1000),
    )
    recorder.add_frame(
        12, 1066, None, None,
        t_capture_ns=20_000,
        t_inference_done_ns=21_000,
    )

    saved = recorder.save(tmp_path)
    loaded = load_geometry_session(saved)

    assert loaded.frame_count == 2
    assert loaded.frame_ids.tolist() == [10, 12]
    assert loaded.timestamp_ms.tolist() == [1000, 1066]
    assert loaded.t_capture_ns.tolist() == [10_000, 20_000]
    assert loaded.t_inference_done_ns.tolist() == [12_500, 21_000]
    assert loaded.landmarks_raw.dtype == np.float32
    assert loaded.face_matrices.dtype == np.float32
    assert loaded.reference_values.dtype == np.float64
    assert np.array_equal(loaded.landmarks_raw[0], raw)
    assert np.array_equal(loaded.face_matrices[0], matrix)
    assert np.isnan(loaded.landmarks_raw[1]).all()
    assert np.isnan(loaded.face_matrices[1]).all()
    assert loaded.reference_valid.tolist() == [True, False]
    assert loaded.reference_values[0, 0] == 1.125
    assert np.isnan(loaded.reference_values[1]).all()
    assert list(loaded.replay())[0][0:2] == (10, 1000)
    assert list(loaded.replay())[1][2:] == (None, None)

    manifest = json.loads((saved / "session.json").read_text())
    assert manifest["schema_version"] == 1
    assert manifest["frame_count"] == 2
    assert manifest["capture"]["mediapipe"]["running_mode"] == "VIDEO"
    assert manifest["capture"]["preprocessing"][0] == "cv2.flip(horizontal)"
    assert manifest["environment"]["numpy"]
    assert manifest["arrays_sha256"]


def test_session_preserves_landmarks_when_matrix_is_missing(tmp_path):
    recorder = _recorder()
    raw = np.zeros((478, 3), dtype=np.float32)
    recorder.add_frame(
        0, 100, raw, None, t_capture_ns=1000, t_inference_done_ns=1100
    )
    loaded = load_geometry_session(recorder.save(tmp_path))
    frame = next(loaded.replay())
    assert frame[2] is not None
    assert frame[3] is None


def test_session_rejects_non_float32_raw_inputs():
    recorder = _recorder()
    with pytest.raises(ValueError, match="dtype float32"):
        recorder.add_frame(
            0, 100, np.zeros((478, 3), dtype=np.float64), np.eye(4, dtype=np.float32),
            t_capture_ns=1000, t_inference_done_ns=1100,
        )


def test_session_rejects_reference_from_another_frame():
    recorder = _recorder()
    with pytest.raises(ValueError, match="identity"):
        recorder.add_frame(
            0, 100, np.zeros((478, 3), dtype=np.float32), np.eye(4, dtype=np.float32),
            t_capture_ns=1000, t_inference_done_ns=1100,
            reference=_sample_reference(1, 100),
        )


def test_session_detects_archive_corruption(tmp_path):
    recorder = _recorder()
    recorder.add_frame(
        0, 100, None, None, t_capture_ns=1000, t_inference_done_ns=1100
    )
    saved = recorder.save(tmp_path)
    archive = saved / "frames.npz"
    archive.write_bytes(archive.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_geometry_session(saved)


def test_session_requires_monotonic_frame_ids_and_timestamps():
    recorder = _recorder()
    recorder.add_frame(
        2, 100, None, None, t_capture_ns=1000, t_inference_done_ns=1100
    )
    with pytest.raises(ValueError, match="frame_id"):
        recorder.add_frame(
            2, 133, None, None, t_capture_ns=2000, t_inference_done_ns=2100
        )
    with pytest.raises(ValueError, match="timestamp_ms"):
        recorder.add_frame(
            3, 100, None, None, t_capture_ns=3000, t_inference_done_ns=3100
        )


def test_saved_session_replays_against_independent_live_path_at_one_e_minus_nine(tmp_path):
    from test_geometry_replay import _live_reference, _observations

    frames = _observations()
    live_values = _live_reference(frames)
    recorder = _recorder()
    for (frame_id, timestamp_ms, raw, matrix), values in zip(
        frames, live_values, strict=True
    ):
        reference = None
        if values is not None:
            reference = GeometryReplayOutput(
                frame_id=frame_id,
                timestamp_ms=timestamp_ms,
                position_cm=values[0:3].copy(),
                rotation_wxyz=values[3:7].copy(),
                scale_scene_units=float(values[7]),
                left_temple_cm=values[8:11].copy(),
                right_temple_cm=values[11:14].copy(),
                projection=CameraProjection(
                    focal_x_px=float(values[14]),
                    focal_y_px=float(values[15]),
                    principal_x_px=float(values[16]),
                    principal_y_px=float(values[17]),
                    frame_width=640,
                    frame_height=480,
                    reprojection_error_px=float(values[18]),
                ),
            )
        recorder.add_frame(
            frame_id,
            timestamp_ms,
            raw,
            matrix,
            t_capture_ns=timestamp_ms * 1_000_000,
            t_inference_done_ns=timestamp_ms * 1_000_000 + 2_000_000,
            reference=reference,
        )

    session = load_geometry_session(recorder.save(tmp_path))
    comparison = compare_geometry_session(session, tolerance=1e-9)
    assert comparison.frames_compared == session.frame_count
    assert comparison.reference_frames == int(np.count_nonzero(session.reference_valid))
    assert comparison.passed
    assert comparison.mismatched_frames == ()
    assert comparison.max_absolute_error <= 1e-9
    assert comparison.dropped_input_frames == 0

    # A replay pose without a live reference is a mismatch, not an unchecked frame.
    outputs = replay_geometry_session(session)
    replay_pose_index = next(i for i, output in enumerate(outputs) if output is not None)
    missing_live_mask = session.reference_valid.copy()
    missing_live_values = session.reference_values.copy()
    missing_live_mask[replay_pose_index] = False
    missing_live_values[replay_pose_index] = np.nan
    missing_live_session = replace(
        session,
        reference_valid=missing_live_mask,
        reference_values=missing_live_values,
    )
    missing_live_comparison = compare_geometry_session(
        missing_live_session, tolerance=1e-9
    )
    assert missing_live_comparison.frames_compared == session.frame_count
    assert missing_live_comparison.mismatched_frames == (
        int(session.frame_ids[replay_pose_index]),
    )
    assert not missing_live_comparison.passed

    # Conversely, a live pose where replay has none must also be reported.
    no_replay_pose_index = next(i for i, output in enumerate(outputs) if output is None)
    missing_replay_mask = session.reference_valid.copy()
    missing_replay_values = session.reference_values.copy()
    missing_replay_mask[no_replay_pose_index] = True
    missing_replay_values[no_replay_pose_index] = _reference_vector(
        _sample_reference(
            int(session.frame_ids[no_replay_pose_index]),
            int(session.timestamp_ms[no_replay_pose_index]),
        )
    )
    missing_replay_session = replace(
        session,
        reference_valid=missing_replay_mask,
        reference_values=missing_replay_values,
    )
    missing_replay_comparison = compare_geometry_session(
        missing_replay_session, tolerance=1e-9
    )
    assert missing_replay_comparison.frames_compared == session.frame_count
    assert missing_replay_comparison.mismatched_frames == (
        int(session.frame_ids[no_replay_pose_index]),
    )
    assert not missing_replay_comparison.passed

    incomplete_metadata = dict(session.metadata)
    incomplete_metadata["capture"] = {"recording": {"dropped_frames": 2}}
    incomplete_session = replace(session, metadata=incomplete_metadata)
    incomplete_comparison = compare_geometry_session(
        incomplete_session, tolerance=1e-9
    )
    assert incomplete_comparison.mismatched_frames == ()
    assert incomplete_comparison.dropped_input_frames == 2
    assert not incomplete_comparison.passed
