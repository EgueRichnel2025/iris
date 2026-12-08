from types import SimpleNamespace

import numpy as np

import iris.main_window as main_window_module
from iris.main_window import MainWindow


class FakeGlassesView:
    def __init__(self, reference):
        self.reference = reference
        self.calls = []

    def set_face_binding(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.reference


class FakeCapture:
    def __init__(self, *args, **kwargs):
        self.init_args = args
        self.init_kwargs = kwargs
        self.submissions = []

    def submit(self, *args, **kwargs):
        self.submissions.append((args, kwargs))
        return True


def test_geometry_frame_routing_records_actual_view_reference(monkeypatch, tmp_path):
    reference = object()
    view = FakeGlassesView(reference)
    view._pose_smoother = SimpleNamespace(alpha=0.35)
    fake = SimpleNamespace(
        glasses_view=view,
        _geometry_recording_requested=True,
        _geometry_capture=None,
        _geometry_session_root=tmp_path,
        _geometry_requested_session_id="routing-test",
        _update_geometry_recording_controls=lambda: None,
    )
    monkeypatch.setattr(main_window_module, "GeometrySessionCapture", FakeCapture)
    raw = np.zeros((478, 3), dtype=np.float32)
    matrix = np.eye(4, dtype=np.float32)
    packet = SimpleNamespace(
        reset_binding=False,
        binding_landmarks=raw,
        face_matrix=matrix,
        projection=object(),
        frame_id=14,
        timestamp_ms=466,
        frame_width=640,
        frame_height=480,
        capture_metadata={"camera": {"backend": "test"}, "processing": {"pose_alpha": 0.35}},
        model_path="model.task",
        landmarks_raw=raw,
        t_capture_ns=10_000,
        t_inference_done_ns=12_000,
    )

    MainWindow._process_geometry_frame(fake, packet)

    assert len(view.calls) == 1
    assert view.calls[0][1] == {"frame_id": 14, "timestamp_ms": 466}
    assert fake._geometry_capture.init_kwargs["processing"] == {"pose_alpha": 0.35}
    assert fake._geometry_capture.submissions[0][1]["reference"] is reference


def test_geometry_frame_without_face_resets_live_view_and_stays_recordable(tmp_path):
    view = FakeGlassesView(reference=None)
    fake = SimpleNamespace(
        glasses_view=view,
        _geometry_recording_requested=False,
        _geometry_capture=None,
        _geometry_session_root=tmp_path,
        _geometry_requested_session_id=None,
    )
    packet = SimpleNamespace(
        reset_binding=True,
        binding_landmarks=None,
    )

    MainWindow._process_geometry_frame(fake, packet)

    assert len(view.calls) == 1
    assert view.calls[0][0] == (None,)


def test_starting_geometry_session_resets_live_pose_before_camera_stream():
    view = FakeGlassesView(reference=None)

    class FakeCamera:
        capture_metadata_ready = True

        def __init__(self):
            self.enabled_values = []

        def isRunning(self):
            return True

        def set_geometry_stream_enabled(self, enabled):
            self.enabled_values.append(enabled)

    camera = FakeCamera()
    fake = SimpleNamespace(
        glasses_view=view,
        camera=camera,
        _geometry_recording_requested=False,
        _geometry_capture=None,
        _geometry_requested_session_id=None,
        _update_geometry_recording_controls=lambda: None,
        geometry_status_label=SimpleNamespace(setToolTip=lambda _value: None),
    )

    MainWindow.start_geometry_recording(fake, "explicit-session")

    assert view.calls == [((None,), {})]
    assert camera.enabled_values == [True]
    assert fake._geometry_recording_requested is True
    assert fake._geometry_requested_session_id == "explicit-session"


def test_legacy_live_binding_signal_updates_and_clears_glasses_view():
    view = FakeGlassesView(reference=None)
    fake = SimpleNamespace(glasses_view=view)
    landmarks = np.zeros((478, 3), dtype=np.float32)
    matrix = np.eye(4, dtype=np.float32)
    projection = object()

    MainWindow._update_glasses_binding(fake, (landmarks, matrix, projection))
    MainWindow._update_glasses_binding(fake, None)

    assert view.calls[0][0] == (landmarks, matrix, projection)
    assert view.calls[1][0] == (None,)
