"""Qt Quick 3D camera compositor for independently bound glasses components."""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QImage, QQuaternion, QVector3D
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtQuickWidgets import QQuickWidget

from iris.vision.face_transform import (
    GLASSES_MODEL_SCALE_PERCENT,
    face_model_anchor_position,
)
from iris.vision.glasses_binding import (
    GLB_LEFT_TEMPLE_HINGE_METERS,
    GLB_RIGHT_TEMPLE_HINGE_METERS,
    estimate_glasses_binding_pose,
)


class CameraImageProvider(QQuickImageProvider):
    """Serve the latest camera image to QML without temporary files."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._image = QImage(1, 1, QImage.Format.Format_RGB888)
        self._image.fill(Qt.GlobalColor.black)

    def set_image(self, image):
        with self._lock:
            self._image = image.copy()

    def requestImage(self, _image_id, size, requested_size):  # noqa: N802
        with self._lock:
            image = self._image.copy()
        if requested_size.isValid():
            image = image.scaled(
                requested_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


def _quaternion_from_rotation(matrix: np.ndarray) -> QQuaternion:
    trace = float(np.trace(matrix))
    if trace > 0:
        scale = np.sqrt(trace + 1.0) * 2.0
        w, x, y, z = (
            0.25 * scale,
            (matrix[2, 1] - matrix[1, 2]) / scale,
            (matrix[0, 2] - matrix[2, 0]) / scale,
            (matrix[1, 0] - matrix[0, 1]) / scale,
        )
    elif matrix[0, 0] > matrix[1, 1] and matrix[0, 0] > matrix[2, 2]:
        scale = np.sqrt(1.0 + matrix[0, 0] - matrix[1, 1] - matrix[2, 2]) * 2.0
        w, x, y, z = (
            (matrix[2, 1] - matrix[1, 2]) / scale,
            0.25 * scale,
            (matrix[0, 1] + matrix[1, 0]) / scale,
            (matrix[0, 2] + matrix[2, 0]) / scale,
        )
    elif matrix[1, 1] > matrix[2, 2]:
        scale = np.sqrt(1.0 + matrix[1, 1] - matrix[0, 0] - matrix[2, 2]) * 2.0
        w, x, y, z = (
            (matrix[0, 2] - matrix[2, 0]) / scale,
            (matrix[0, 1] + matrix[1, 0]) / scale,
            0.25 * scale,
            (matrix[1, 2] + matrix[2, 1]) / scale,
        )
    else:
        scale = np.sqrt(1.0 + matrix[2, 2] - matrix[0, 0] - matrix[1, 1]) * 2.0
        w, x, y, z = (
            (matrix[1, 0] - matrix[0, 1]) / scale,
            (matrix[0, 2] + matrix[2, 0]) / scale,
            (matrix[1, 2] + matrix[2, 1]) / scale,
            0.25 * scale,
        )
    result = QQuaternion(float(w), float(x), float(y), float(z))
    result.normalize()
    return result


def decompose_face_transform(facial_transformation_matrix):
    matrix = np.asarray(facial_transformation_matrix, dtype=np.float64)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("facial_transformation_matrix must be a finite 4x4 matrix")
    basis = matrix[:3, :3]
    scales = np.linalg.norm(basis, axis=0)
    if np.any(scales <= 1e-8):
        raise ValueError("face transform contains a degenerate scale")
    rotation = basis / scales[np.newaxis, :]
    u, _, vt = np.linalg.svd(rotation)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    quaternion = _quaternion_from_rotation(rotation)
    return QVector3D(*(float(value) for value in matrix[:3, 3])), quaternion.toEulerAngles()


class FacePoseSmoother:
    """Smooth face translation and orientation without changing model scale."""

    def __init__(self, alpha: float = 0.35):
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be in (0, 1]")
        self.alpha = float(alpha)
        self.position = None
        self.rotation = None
        self.scale = None

    def reset(self):
        self.position = None
        self.rotation = None
        self.scale = None

    def update(self, matrix):
        if matrix is None:
            self.reset()
            return None
        decompose_face_transform(matrix)
        anchored_position = face_model_anchor_position(matrix)
        position = QVector3D(*(float(value) for value in anchored_position))
        basis = np.asarray(matrix, dtype=np.float64)[:3, :3]
        scales = np.linalg.norm(basis, axis=0)
        basis = basis / scales[np.newaxis, :]
        u, _, vt = np.linalg.svd(basis)
        rotation_matrix = u @ vt
        if np.linalg.det(rotation_matrix) < 0:
            u[:, -1] *= -1
            rotation_matrix = u @ vt
        current_rotation = _quaternion_from_rotation(rotation_matrix)

        if self.position is None or self.rotation is None:
            self.position = position
            self.rotation = current_rotation
        else:
            previous = self.position
            self.position = QVector3D(
                previous.x() + self.alpha * (position.x() - previous.x()),
                previous.y() + self.alpha * (position.y() - previous.y()),
                previous.z() + self.alpha * (position.z() - previous.z()),
            )
            self.rotation = QQuaternion.slerp(
                self.rotation, current_rotation, self.alpha
            )
            self.rotation.normalize()
        return self.position, QQuaternion(self.rotation)

    def update_pose(self, position, rotation_matrix, scale):
        target_position = QVector3D(*(float(value) for value in position))
        target_rotation = _quaternion_from_rotation(
            np.asarray(rotation_matrix, dtype=np.float64)
        )
        target_scale = float(scale)
        if self.position is None or self.rotation is None or self.scale is None:
            self.position = target_position
            self.rotation = target_rotation
            self.scale = target_scale
        else:
            self.position = QVector3D(
                self.position.x() + self.alpha * (target_position.x() - self.position.x()),
                self.position.y() + self.alpha * (target_position.y() - self.position.y()),
                self.position.z() + self.alpha * (target_position.z() - self.position.z()),
            )
            self.rotation = QQuaternion.slerp(self.rotation, target_rotation, self.alpha)
            self.rotation.normalize()
            self.scale += self.alpha * (target_scale - self.scale)
        return (
            QVector3D(self.position),
            QQuaternion(self.rotation),
            float(self.scale),
        )


def compute_glasses_hinge_positions(position, rotation, scale_scene_units):
    """Place each split temple at its mechanical pivot on the front frame.

    The branch GLBs are authored around their hinge origins. Their world
    positions must therefore be derived from the fitted front-frame pose,
    not from facial contour landmarks or estimated ear-root locations.
    """
    scale = float(scale_scene_units)
    coordinates = (
        float(position.x()), float(position.y()), float(position.z()), scale
    )
    if not np.isfinite(coordinates).all() or scale <= 0.0:
        raise ValueError("glasses pose must have finite coordinates and positive scale")

    normalized_rotation = QQuaternion(rotation)
    if normalized_rotation.isNull():
        raise ValueError("glasses rotation must be non-zero")
    normalized_rotation.normalize()

    def transform_hinge(local_position_m):
        local_offset = QVector3D(
            *(float(value * scale) for value in local_position_m)
        )
        return position + normalized_rotation.rotatedVector(local_offset)

    return {
        "left": transform_hinge(GLB_LEFT_TEMPLE_HINGE_METERS),
        "right": transform_hinge(GLB_RIGHT_TEMPLE_HINGE_METERS),
    }


def compute_smoothed_glasses_pose(landmarks, matrix, projection, smoother):
    """Run the exact binding and pose-smoothing step used by the live view.

    Missing input resets the pose smoother. A geometrically rejected binding
    hides the glasses but deliberately preserves smoother state, matching the
    existing live behavior.
    """
    if landmarks is None or matrix is None or projection is None:
        smoother.reset()
        return None

    binding = estimate_glasses_binding_pose(landmarks, matrix, projection)
    if binding is None:
        return None

    position, rotation, scale = smoother.update_pose(
        binding.position_cm,
        binding.rotation,
        binding.scale_scene_units,
    )
    # Compute the pivots from the *smoothed* front-frame pose. This guarantees
    # the branch roots remain mechanically attached while the face moves.
    hinge_positions = compute_glasses_hinge_positions(position, rotation, scale)
    return position, rotation, scale, hinge_positions


class GlassesQuickView(QQuickWidget):
    """Display the camera and independently head-bound glasses components."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._provider = CameraImageProvider()
        self.engine().addImageProvider("camera", self._provider)
        self._frame_number = 0
        self._pose_smoother = FacePoseSmoother(alpha=0.35)
        desktop_root = Path(__file__).resolve().parents[1]
        assets = desktop_root / "assets" / "models" / "accessories"
        qml_path = desktop_root / "iris" / "ui" / "qml" / "glasses_view.qml"
        model_paths = {
            "modelSource": assets / "rectangular-acetate-glasses-front.glb",
            "leftTempleSource": assets / "rectangular-acetate-glasses-left-temple.glb",
            "rightTempleSource": assets / "rectangular-acetate-glasses-right-temple.glb",
        }
        if not qml_path.is_file() or any(not path.is_file() for path in model_paths.values()):
            raise FileNotFoundError("IRIS Quick 3D QML or split glasses assets are missing")
        self.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.setClearColor(Qt.GlobalColor.black)
        self.setSource(QUrl.fromLocalFile(str(qml_path)))
        if self.status() == QQuickWidget.Status.Error:
            errors = "; ".join(error.toString() for error in self.errors())
            raise RuntimeError(f"Cannot load IRIS Quick 3D view: {errors}")
        root = self.rootObject()
        for prop, path in model_paths.items():
            root.setProperty(prop, QUrl.fromLocalFile(str(path)))
        root.setProperty("modelScale", 88.76)
        root.setProperty("frameSource", "image://camera/frame/0")

    def set_video_frame(self, frame_rgb: np.ndarray):
        frame = np.asarray(frame_rgb)
        if frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
            raise ValueError("frame_rgb must be an HxWx3 uint8 RGB image")
        height, width, _ = frame.shape
        image = QImage(
            np.ascontiguousarray(frame).data, width, height, width * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        self._provider.set_image(image)
        self._frame_number += 1
        self.rootObject().setProperty(
            "frameSource", f"image://camera/frame/{self._frame_number}"
        )

    def set_face_transform(self, matrix):
        root = self.rootObject()
        pose = self._pose_smoother.update(matrix)
        if pose is None:
            root.setProperty("hasFace", False)
            return
        position, rotation = pose
        root.setProperty("facePosition", position)
        root.setProperty("faceRotation", rotation)
        root.setProperty("hasFace", True)

    def set_face_binding(
        self, landmarks, matrix=None, projection=None, *, frame_id=None, timestamp_ms=None
    ):
        """Update the live glasses and return the exact post-smoothing reference."""
        root = self.rootObject()
        if landmarks is None or matrix is None or projection is None:
            self._pose_smoother.reset()
            root.setProperty("hasFace", False)
            return None

        pose = compute_smoothed_glasses_pose(
            landmarks, matrix, projection, self._pose_smoother
        )
        if pose is None:
            root.setProperty("hasFace", False)
            return None
        position, rotation, scale, smoothed_temples = pose
        if smoothed_temples is None:
            root.setProperty("hasFace", False)
            return None
        root.setProperty("facePosition", position)
        root.setProperty("faceRotation", rotation)
        root.setProperty("modelScale", scale)
        root.setProperty("leftTemplePosition", smoothed_temples["left"])
        root.setProperty("rightTemplePosition", smoothed_temples["right"])
        root.setProperty("hasFace", True)

        if frame_id is None or timestamp_ms is None:
            return None
        from iris.vision.geometry_replay import GeometryReplayOutput

        return GeometryReplayOutput(
            frame_id=int(frame_id),
            timestamp_ms=int(timestamp_ms),
            position_cm=np.asarray(
                (position.x(), position.y(), position.z()), dtype=np.float64
            ),
            rotation_wxyz=np.asarray(
                (rotation.scalar(), rotation.x(), rotation.y(), rotation.z()),
                dtype=np.float64,
            ),
            scale_scene_units=float(scale),
            left_temple_cm=np.asarray(
                (smoothed_temples["left"].x(), smoothed_temples["left"].y(),
                 smoothed_temples["left"].z()), dtype=np.float64
            ),
            right_temple_cm=np.asarray(
                (smoothed_temples["right"].x(), smoothed_temples["right"].y(),
                 smoothed_temples["right"].z()), dtype=np.float64
            ),
            projection=projection,
        )

    def set_camera_projection(self, vertical_fov: float, principal_x: float, principal_y: float):
        from PySide6.QtGui import QVector2D
        self.rootObject().setProperty("cameraFov", float(vertical_fov))
        self.rootObject().setProperty(
            "principalPoint", QVector2D(float(principal_x), float(principal_y))
        )

    def set_glasses_enabled(self, enabled: bool):
        self.rootObject().setProperty("glassesEnabled", bool(enabled))
