"""Qt Quick 3D renderer for the live IRIS baseball-cap accessory."""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QImage, QVector2D
from PySide6.QtQuickWidgets import QQuickWidget

from iris.qt_quick_glasses import CameraImageProvider, FacePoseSmoother
from iris.vision.cap_binding import estimate_cap_binding_pose


class CapQuickView(QQuickWidget):
    """Render the cap GLB over the camera feed using the tracked head pose."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._provider = CameraImageProvider()
        self.engine().addImageProvider("camera", self._provider)
        self._frame_number = 0
        self._pose_smoother = FacePoseSmoother(alpha=0.35)

        desktop_root = Path(__file__).resolve().parents[1]
        assets = desktop_root / "assets" / "models" / "accessories"
        model_path = assets / "baseball-cap-black.glb"
        qml_path = desktop_root / "iris" / "ui" / "qml" / "cap_view.qml"
        if not model_path.is_file() or not qml_path.is_file():
            raise FileNotFoundError("IRIS cap QML or baseball-cap GLB asset is missing")

        self.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.setClearColor(Qt.GlobalColor.black)
        self.setSource(QUrl.fromLocalFile(str(qml_path)))
        if self.status() == QQuickWidget.Status.Error:
            errors = "; ".join(error.toString() for error in self.errors())
            raise RuntimeError(f"Cannot load IRIS cap view: {errors}")

        root = self.rootObject()
        root.setProperty("modelSource", QUrl.fromLocalFile(str(model_path)))
        root.setProperty("modelScale", 1.0)
        root.setProperty("frameSource", "image://camera/frame/0")

    def set_video_frame(self, frame_rgb: np.ndarray) -> None:
        frame = np.asarray(frame_rgb)
        if frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
            raise ValueError("frame_rgb must be an HxWx3 uint8 RGB image")
        height, width, _ = frame.shape
        image = QImage(
            np.ascontiguousarray(frame).data,
            width,
            height,
            width * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        self._provider.set_image(image)
        self._frame_number += 1
        self.rootObject().setProperty(
            "frameSource", f"image://camera/frame/{self._frame_number}"
        )

    def set_face_binding(
        self,
        landmarks,
        matrix=None,
        projection=None,
        *,
        frame_id=None,
        timestamp_ms=None,
    ):
        root = self.rootObject()
        if landmarks is None or matrix is None or projection is None:
            self._pose_smoother.reset()
            root.setProperty("hasFace", False)
            return None

        pose = estimate_cap_binding_pose(landmarks, matrix, projection)
        if pose is None:
            self._pose_smoother.reset()
            root.setProperty("hasFace", False)
            return None

        position, rotation, scale = self._pose_smoother.update_pose(
            pose.position_cm,
            pose.rotation,
            pose.scale_scene_units,
        )
        root.setProperty("capPosition", position)
        root.setProperty("capRotation", rotation)
        root.setProperty("modelScale", float(scale))
        root.setProperty("hasFace", True)
        return pose

    def set_camera_projection(
        self, vertical_fov: float, principal_x: float, principal_y: float
    ) -> None:
        root = self.rootObject()
        root.setProperty("cameraFov", float(vertical_fov))
        root.setProperty(
            "principalPoint",
            QVector2D(float(principal_x), float(principal_y)),
        )

    def set_cap_enabled(self, enabled: bool) -> None:
        self.rootObject().setProperty("capEnabled", bool(enabled))
        if not enabled:
            self._pose_smoother.reset()
            self.rootObject().setProperty("hasFace", False)
