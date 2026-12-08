import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

import iris.main_window as main_window_module
from iris.main_window import MainWindow


class FakeSignal:
    def connect(self, _callback):
        return None


class FakeCamera:
    def __init__(self):
        for name in (
            "image_ready", "video_frame_ready", "face_binding_updated",
            "geometry_frame_ready", "camera_projection_updated",
            "raw_frame_ready", "camera_ready", "camera_error", "fps_updated",
            "face_count_updated", "head_pose_updated", "vision_error",
        ):
            setattr(self, name, FakeSignal())
        self.running = False
        self.metadata_ready = False
        self.geometry_stream_values = []

    @property
    def capture_metadata_ready(self):
        return self.metadata_ready

    def isRunning(self):
        return self.running

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def set_effect(self, _effect):
        return None

    def set_accessory(self, _accessory):
        return None

    def set_geometry_stream_enabled(self, enabled):
        self.geometry_stream_values.append(bool(enabled))


class FakeGlassesView(QWidget):
    def __init__(self):
        super().__init__()
        self.face_binding_calls = []

    def set_face_binding(self, *args, **kwargs):
        self.face_binding_calls.append((args, kwargs))
        return None

    def set_glasses_enabled(self, _enabled):
        return None


@pytest.fixture
def window_factory(monkeypatch):
    app = QApplication.instance() or QApplication([])
    camera_instances = []

    def camera_factory():
        camera = FakeCamera()
        camera_instances.append(camera)
        return camera

    monkeypatch.setattr(main_window_module, "CameraThread", camera_factory)
    monkeypatch.setattr(main_window_module, "GlassesQuickView", FakeGlassesView)
    monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)

    def create():
        window = MainWindow()
        return window, camera_instances[-1]

    yield create
    for widget in app.topLevelWidgets():
        widget.close()


def test_geometry_session_controls_require_ready_camera_and_manual_start(
    window_factory,
):
    window, camera = window_factory()

    assert not window.geometry_start_button.isEnabled()
    assert not window.geometry_stop_button.isEnabled()
    assert "INACTIVE" in window.geometry_status_label.text()
    notices = [
        label.text() for label in window.findChildren(main_window_module.QLabel)
    ]
    assert any(
        "landmarks faciaux bruts" in text and "aucune vidéo" in text.lower()
        for text in notices
    )

    camera.running = True
    window._update_geometry_recording_controls()
    assert not window.geometry_start_button.isEnabled()
    assert "INITIALISATION" in window.geometry_status_label.text()

    camera.metadata_ready = True
    window._update_geometry_recording_controls()
    assert window.geometry_start_button.isEnabled()
    assert not window.geometry_stop_button.isEnabled()
    assert "PRÊT" in window.geometry_status_label.text()

    # The stream remains disabled until the user clicks the explicit start control.
    assert camera.geometry_stream_values == []
    window.geometry_start_button.click()
    assert camera.geometry_stream_values == [True]
    assert window._geometry_recording_requested is True
    assert not window.geometry_start_button.isEnabled()
    assert window.geometry_stop_button.isEnabled()
    assert "ARMEMENT" in window.geometry_status_label.text()

    # Stopping before the first geometry packet cancels the request cleanly.
    window.geometry_stop_button.click()
    assert camera.geometry_stream_values == [True, False]
    assert window._geometry_recording_requested is False
    assert not window.geometry_stop_button.isEnabled()
    assert "ANNULÉE" in window.geometry_status_label.text()


def test_geometry_session_stop_saves_capture_and_shows_frame_count(
    window_factory, tmp_path
):
    window, camera = window_factory()
    camera.running = True
    camera.metadata_ready = True
    window._update_geometry_recording_controls()
    window.geometry_start_button.click()

    class FakeCapture:
        written_frames = 23

        def stop_and_save(self):
            assert window._geometry_saving is True
            assert "SAUVEGARDE" in window.geometry_status_label.text()
            assert not window.geometry_start_button.isEnabled()
            assert not window.geometry_stop_button.isEnabled()
            return tmp_path / "session-test"

    expected_path = tmp_path / "session-test"
    window._geometry_capture = FakeCapture()
    window._update_geometry_recording_controls()
    assert "ENREGISTREMENT" in window.geometry_status_label.text()
    assert not window.geometry_start_button.isEnabled()
    assert window.geometry_stop_button.isEnabled()
    window.geometry_stop_button.click()

    assert window._geometry_recording_requested is False
    assert window._geometry_capture is None
    assert not window.geometry_stop_button.isEnabled()
    assert window.geometry_status_label.text() == "SESSION SAUVEGARDÉE · 23 FRAMES"
    assert window.geometry_status_label.toolTip() == str(expected_path)
    assert window._geometry_last_session_path == expected_path

