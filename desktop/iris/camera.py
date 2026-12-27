"""Threaded webcam capture, face tracking, and frame processing."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from threading import Lock
from typing import Any

import numpy as np

import cv2
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from iris.accessories import apply_accessory
from iris.effects import apply_effect, enhance_camera_lighting
from iris.vision.camera_calibration import CameraProjectionCalibrator
from iris.vision.face_landmarker import FaceLandmarker
from iris.vision.head_pose import HeadPoseEstimator
from iris.vision.pipeline import FaceVisionPipeline


def camera_backend() -> int:
    """Select the native camera backend for the current operating system."""
    if sys.platform.startswith("linux"):
        return cv2.CAP_V4L2
    if sys.platform == "win32":
        return cv2.CAP_DSHOW
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_ANY


@dataclass(frozen=True, slots=True)
class GeometryFramePacket:
    """One camera frame's raw geometry and the exact live-view binding inputs."""

    frame_id: int
    timestamp_ms: int
    t_capture_ns: int
    t_inference_done_ns: int
    frame_width: int
    frame_height: int
    landmarks_raw: np.ndarray | None
    face_matrix: np.ndarray | None
    binding_landmarks: np.ndarray | None
    projection: Any | None
    reset_binding: bool
    capture_metadata: dict[str, Any]
    model_path: str | None


class CameraThread(QThread):
    """Read webcam frames and run face tracking away from the GUI thread."""

    image_ready = Signal(QImage)
    video_frame_ready = Signal(object)
    raw_frame_ready = Signal(object)
    camera_ready = Signal(str)
    camera_error = Signal(str)
    vision_error = Signal(str)
    face_count_updated = Signal(int)
    head_pose_updated = Signal(float, float, float)
    face_transform_updated = Signal(object)
    face_binding_updated = Signal(object)
    geometry_frame_ready = Signal(object)
    camera_projection_updated = Signal(float, float, float)
    fps_updated = Signal(float)

    def __init__(
        self,
        camera_index: int = 0,
        *,
        vision_pipeline: Any | None = None,
        pose_estimator: Any | None = None,
    ) -> None:
        super().__init__()
        self.camera_index = camera_index
        self._running = False
        self._effect = "original"
        self._accessory = "none"
        self._vision_pipeline = vision_pipeline
        self._projection_calibrator = CameraProjectionCalibrator()
        self._current_projection = None
        self._pose_estimator = (
            pose_estimator if pose_estimator is not None else HeadPoseEstimator()
        )
        self._capture_metadata: dict[str, Any] = {}
        self._model_path: str | None = None
        self._geometry_stream_enabled = False
        self._geometry_stream_reset_pending = False
        self._geometry_stream_lock = Lock()

    def set_effect(self, effect: str) -> None:
        self._effect = effect

    def set_accessory(self, accessory: str) -> None:
        self._accessory = accessory

    @property
    def capture_metadata_ready(self) -> bool:
        """Whether the first processed camera frame supplied capture metadata."""
        return bool(self._capture_metadata)

    def set_geometry_stream_enabled(self, enabled: bool) -> None:
        """Enable detailed per-frame geometry packets only during a session."""
        with self._geometry_stream_lock:
            enabled = bool(enabled)
            if enabled and not self._geometry_stream_enabled:
                self._geometry_stream_reset_pending = True
            elif not enabled:
                self._geometry_stream_reset_pending = False
            self._geometry_stream_enabled = enabled

    def stop(self) -> None:
        self._running = False
        self.wait(3000)

    def _create_vision_pipeline(self) -> FaceVisionPipeline:
        if self._vision_pipeline is not None:
            return self._vision_pipeline
        return FaceVisionPipeline(FaceLandmarker(), smoother_alpha=0.65)

    def _build_capture_metadata(
        self, capture, vision_pipeline, width: int, height: int, camera_index: int
    ) -> tuple[dict[str, Any], str | None]:
        detector = getattr(vision_pipeline, "detector", None)
        model_path = getattr(detector, "model_path", None)
        try:
            backend_name = capture.getBackendName()
        except Exception:
            backend_name = f"opencv:{camera_backend()}"

        def finite_camera_value(property_id: int) -> float | None:
            getter = getattr(capture, "get", None)
            if getter is None:
                return None
            try:
                value = float(getter(property_id))
            except Exception:
                return None
            return value if np.isfinite(value) else None

        mediapipe_options = {
            "running_mode": "VIDEO",
            "num_faces": getattr(detector, "num_faces", None),
            "min_detection_confidence": getattr(detector, "min_detection_confidence", None),
            "min_presence_confidence": getattr(detector, "min_presence_confidence", None),
            "min_tracking_confidence": getattr(detector, "min_tracking_confidence", None),
            "output_facial_transformation_matrixes": True,
            "delegate": "MediaPipe BaseOptions default",
        }
        metadata = {
            "camera": {
                "index": int(camera_index),
                "backend": backend_name,
                "requested_width": 1280,
                "requested_height": 720,
                "actual_width": int(width),
                "actual_height": int(height),
                "reported_fps": finite_camera_value(cv2.CAP_PROP_FPS),
                "mirror_horizontal": True,
            },
            "mediapipe": mediapipe_options,
            "preprocessing": [
                "cv2.flip(horizontal)",
                "BGR uint8 -> RGB contiguous -> mp.Image(SRGB)",
            ],
            "processing": {
                "landmark_alpha": float(getattr(vision_pipeline, "smoother_alpha", 0.65)),
                "pose_alpha": 0.35,
                "projection_window_size": int(self._projection_calibrator._samples.maxlen),
                "projection_min_samples": int(self._projection_calibrator.min_samples),
            },
            "video_frame_association": "not_recorded_in_geometry_session_v1",
        }
        return metadata, str(model_path) if model_path is not None else None

    def run(self) -> None:
        capture = cv2.VideoCapture(self.camera_index, camera_backend())
        if not capture.isOpened():
            capture.release()
            self.camera_error.emit(
                "Impossible d'ouvrir la caméra. Vérifie qu'elle est connectée "
                "et qu'aucune autre application ne l'utilise."
            )
            return

        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        self._running = True
        self._projection_calibrator.reset()
        self._current_projection = None
        self._capture_metadata = {}
        self._model_path = None
        self.camera_ready.emit("CAMÉRA ACTIVE")
        frame_count = 0
        frame_id = 0
        last_timestamp_ms = -1
        fps_started = time.perf_counter()
        vision_pipeline = None

        try:
            try:
                vision_pipeline = self._create_vision_pipeline()
                vision_pipeline.open()
            except Exception as exc:
                self.vision_error.emit(f"Suivi facial indisponible : {exc}")
                vision_pipeline = None

            while self._running:
                success, frame = capture.read()
                if not success:
                    self.camera_error.emit("La caméra ne fournit plus d'images.")
                    break

                t_capture_ns = time.monotonic_ns()
                timestamp_ms = max(t_capture_ns // 1_000_000, last_timestamp_ms + 1)
                last_timestamp_ms = timestamp_ms
                current_frame_id = frame_id
                frame_id += 1
                with self._geometry_stream_lock:
                    geometry_stream_for_frame = self._geometry_stream_enabled
                    reset_geometry_before_frame = (
                        geometry_stream_for_frame and self._geometry_stream_reset_pending
                    )
                    if reset_geometry_before_frame:
                        self._geometry_stream_reset_pending = False
                if reset_geometry_before_frame:
                    reset_pipeline = getattr(vision_pipeline, "reset", None)
                    if callable(reset_pipeline):
                        reset_pipeline()
                    self._projection_calibrator.reset()
                    self._current_projection = None
                frame = cv2.flip(frame, 1)
                if vision_pipeline is not None:
                    try:
                        vision_result = vision_pipeline.process(frame, timestamp_ms)
                        t_inference_done_ns = time.monotonic_ns()
                        # The GLB glasses use Qt Quick 3D; other accessories are
                        # composited here so preview, photo, and video share the effect.
                        if self._accessory != "glasses":
                            try:
                                frame = apply_accessory(
                                    frame, self._accessory, vision_result.smoothed_faces
                                )
                            except (ValueError, cv2.error) as exc:
                                self.vision_error.emit(
                                    f"Accessoire indisponible : {exc}"
                                )
                        self.face_count_updated.emit(vision_result.face_count)
                        raw_faces = getattr(
                            vision_result, "faces", vision_result.smoothed_faces
                        )
                        matrices = getattr(vision_result, "facial_transformation_matrices", ())
                        self.face_transform_updated.emit(matrices[0].copy() if matrices else None)
                        reset_binding = not (matrices and raw_faces)
                        if matrices and raw_faces:
                            projection = self._projection_calibrator.update(
                                raw_faces[0],
                                matrices[0],
                                frame.shape[1],
                                frame.shape[0],
                            )
                            if projection is not None:
                                self._current_projection = projection
                                self.camera_projection_updated.emit(
                                    projection.vertical_fov_degrees,
                                    projection.principal_x_normalized,
                                    projection.principal_y_normalized,
                                )
                            if self._current_projection is not None and vision_result.smoothed_faces:
                                binding_landmarks = vision_result.smoothed_faces[0].copy()
                                binding_matrix = matrices[0].copy()
                                binding_projection = self._current_projection
                            else:
                                binding_landmarks = None
                                binding_matrix = matrices[0].copy()
                                binding_projection = self._current_projection
                        else:
                            self._projection_calibrator.reset()
                            self._current_projection = None
                            binding_landmarks = None
                            binding_matrix = None
                            binding_projection = None
                        if vision_result.smoothed_faces:
                            try:
                                pose = self._pose_estimator.estimate(
                                    vision_result.smoothed_faces[0],
                                    frame.shape[1],
                                    frame.shape[0],
                                )
                            except (ValueError, RuntimeError, cv2.error) as exc:
                                self.vision_error.emit(
                                    f"Estimation de pose indisponible : {exc}"
                                )
                                self.head_pose_updated.emit(0.0, 0.0, 0.0)
                            else:
                                self.head_pose_updated.emit(
                                    pose.yaw, pose.pitch, pose.roll
                                )
                        else:
                            self.head_pose_updated.emit(0.0, 0.0, 0.0)

                        if not self._capture_metadata:
                            self._capture_metadata, self._model_path = self._build_capture_metadata(
                                capture, vision_pipeline, frame.shape[1], frame.shape[0],
                                self.camera_index,
                            )
                        with self._geometry_stream_lock:
                            if geometry_stream_for_frame and self._geometry_stream_enabled:
                                raw_landmarks = raw_faces[0].copy() if raw_faces else None
                                face_matrix = matrices[0].copy() if matrices and raw_faces else None
                                self.geometry_frame_ready.emit(GeometryFramePacket(
                                    frame_id=current_frame_id,
                                    timestamp_ms=timestamp_ms,
                                    t_capture_ns=t_capture_ns,
                                    t_inference_done_ns=t_inference_done_ns,
                                    frame_width=frame.shape[1],
                                    frame_height=frame.shape[0],
                                    landmarks_raw=raw_landmarks,
                                    face_matrix=face_matrix,
                                    binding_landmarks=binding_landmarks,
                                    projection=binding_projection,
                                    reset_binding=reset_binding,
                                    capture_metadata=dict(self._capture_metadata),
                                    model_path=self._model_path,
                                ))
                            elif not geometry_stream_for_frame and not self._geometry_stream_enabled:
                                if reset_binding:
                                    self.face_binding_updated.emit(None)
                                elif binding_landmarks is not None:
                                    self.face_binding_updated.emit((
                                        binding_landmarks,
                                        binding_matrix,
                                        binding_projection,
                                    ))
                    except Exception as exc:
                        self.vision_error.emit(f"Erreur du suivi facial : {exc}")
                        vision_pipeline.close()
                        vision_pipeline = None
                        self.face_count_updated.emit(0)
                        self.face_transform_updated.emit(None)
                        self.head_pose_updated.emit(0.0, 0.0, 0.0)

                # Improve a dark webcam feed after inference so MediaPipe keeps
                # receiving the original, unmodified camera pixels.
                illuminated = enhance_camera_lighting(frame)
                processed = apply_effect(illuminated, self._effect)
                rgb = cv2.cvtColor(processed, cv2.COLOR_BGR2RGB)
                height, width, _ = rgb.shape
                image = QImage(
                    rgb.data, width, height, width * 3, QImage.Format.Format_RGB888
                ).copy()

                self.raw_frame_ready.emit(processed.copy())
                self.video_frame_ready.emit(rgb.copy())
                self.image_ready.emit(image)

                frame_count += 1
                elapsed = time.perf_counter() - fps_started
                if frame_count >= 15:
                    self.fps_updated.emit(frame_count / max(elapsed, 0.001))
                    frame_count = 0
                    fps_started = time.perf_counter()
        finally:
            if vision_pipeline is not None:
                vision_pipeline.close()
            capture.release()
            self._running = False
