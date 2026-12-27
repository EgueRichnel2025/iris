import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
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
        self.effects = []
        self.accessories = []

    @property
    def capture_metadata_ready(self):
        return self.metadata_ready

    def isRunning(self):
        return self.running

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def set_effect(self, effect):
        self.effects.append(effect)

    def set_accessory(self, accessory):
        self.accessories.append(accessory)

    def set_geometry_stream_enabled(self, _enabled):
        return None


class FakeGlassesView(QWidget):
    def __init__(self):
        super().__init__()
        self.enabled_values = []
        self.last_frame = None
        self.last_binding = None
        self.framebuffer = QImage(128, 96, QImage.Format.Format_RGBA8888)
        self.framebuffer.fill(0xFF223344)

    def grabFramebuffer(self):
        return self.framebuffer.copy()

    def set_glasses_enabled(self, enabled):
        self.enabled_values.append(bool(enabled))

    def set_video_frame(self, frame):
        self.last_frame = frame

    def set_camera_projection(self, *_args):
        return None

    def set_face_binding(self, *args, **_kwargs):
        self.last_binding = args
        return None

    def set_face_transform(self, _matrix):
        return None


@pytest.fixture
def window_factory(monkeypatch):
    app = QApplication.instance() or QApplication([])
    cameras = []

    def make_camera():
        camera = FakeCamera()
        cameras.append(camera)
        return camera

    monkeypatch.setattr(main_window_module, "CameraThread", make_camera)
    monkeypatch.setattr(main_window_module, "GlassesQuickView", FakeGlassesView)
    monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)

    def create():
        return MainWindow(), cameras[-1]

    yield create
    for widget in app.topLevelWidgets():
        widget.close()


def test_visitor_interface_hides_internal_geometry_tools(window_factory):
    window, _camera = window_factory()

    assert window._capture_mode == "photo"
    assert window.geometry_tools.isHidden()
    assert not hasattr(window, "filter_list")
    assert not hasattr(window, "accessory_list")
    assert window._active_filter_id == "glasses"
    assert window.active_filter_badge.parentWidget() is window.preview_panel
    assert "landmarks faciaux bruts" in window.geometry_tools.findChildren(
        main_window_module.QLabel
    )[-1].text()


def test_only_glasses_filter_is_available_to_visitors(window_factory):
    window, camera = window_factory()

    window._select_filter("cool")
    assert window._active_filter_id == "glasses"
    assert camera.effects[-1] == "original"
    assert camera.accessories[-1] == "glasses"
    assert window.camera_stack.currentWidget() is window.glasses_view
    assert window.preview_status_label.text() == "LUNETTES 3D"
    assert window.glasses_view.enabled_values[-1] is True


def test_photo_capture_saves_the_processed_preview_locally(window_factory, tmp_path):
    window, _camera = window_factory()
    frame = np.full((96, 128, 3), (20, 80, 150), dtype=np.uint8)
    window.current_frame = frame
    window._capture_output_dir = lambda: tmp_path
    shown = []
    window._show_capture_result = lambda *args: shown.append(args)

    window._capture_photo()

    photos = list(tmp_path.glob("iris-photo-*.jpg"))
    assert len(photos) == 1
    saved = cv2.imread(str(photos[0]))
    assert saved is not None and saved.shape == frame.shape
    assert len(shown) == 1
    assert shown[0][0] == "Ta photo est enregistrée"


def test_video_capture_records_and_reopens_an_mp4_preview(window_factory, tmp_path):
    window, _camera = window_factory()
    window.current_frame = np.full((96, 128, 3), (30, 100, 170), dtype=np.uint8)
    window._capture_output_dir = lambda: tmp_path

    window._set_capture_mode("video")
    window._start_video_recording()
    if window._video_writer is None:
        pytest.skip("OpenCV MP4V encoder is unavailable in this environment")

    for _ in range(5):
        window._record_video_frame()
    recorded_path = window._video_path
    window._stop_video_recording(show_result=False)

    assert recorded_path is not None and recorded_path.is_file()
    capture = cv2.VideoCapture(str(recorded_path))
    ok, decoded = capture.read()
    capture.release()
    assert ok
    assert decoded is not None
    assert decoded.shape[:2] == (96, 128)
    assert window._video_writer is None


def test_glasses_badge_is_prominent_in_the_preview_header(window_factory):
    window, _camera = window_factory()
    window.resize(1280, 820)
    window.show()
    QApplication.processEvents()

    assert window.active_filter_badge.isVisible()
    assert window.active_filter_badge.height() == 52
    assert window.active_filter_badge.parentWidget() is window.preview_panel
    assert window.glasses_icon.pixmap() is not None
    assert window.glasses_icon.pixmap().width() == 42
    assert window.active_filter_title.text() == "LUNETTES 3D"
    assert window.active_filter_caption.text() == "FILTRE ACTIF"
    assert window.findChild(main_window_module.QFrame, "filterDock") is None
