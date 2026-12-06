from threading import Event

import numpy as np

from iris.vision.geometry_capture import GeometrySessionCapture
from iris.vision.geometry_session import load_geometry_session


def test_geometry_capture_uses_bounded_queue_and_records_dropped_frames(tmp_path):
    capture = GeometrySessionCapture(
        tmp_path,
        640,
        480,
        metadata={"camera": {"backend": "test"}},
        session_id="bounded-capture",
        queue_capacity=1,
    )
    worker_entered = Event()
    release_worker = Event()
    original_add_frame = capture.recorder.add_frame

    def slow_add_frame(*args, **kwargs):
        worker_entered.set()
        assert release_worker.wait(timeout=3)
        original_add_frame(*args, **kwargs)

    capture.recorder.add_frame = slow_add_frame
    assert capture.submit(
        10, 100, None, None, t_capture_ns=1_000, t_inference_done_ns=1_100
    )
    assert worker_entered.wait(timeout=3)
    assert capture.submit(
        11, 133, None, None, t_capture_ns=2_000, t_inference_done_ns=2_100
    )
    assert not capture.submit(
        12, 166, None, None, t_capture_ns=3_000, t_inference_done_ns=3_100
    )
    assert capture.dropped_frames == 1

    release_worker.set()
    session_path = capture.stop_and_save()
    session = load_geometry_session(session_path)

    assert session.frame_ids.tolist() == [10, 11]
    assert session.metadata["capture"]["recording"] == {
        "queue_capacity": 1,
        "attempted_frames": 3,
        "accepted_frames": 2,
        "written_frames": 2,
        "dropped_frames": 1,
        "dropped_frame_ids": [12],
    }
