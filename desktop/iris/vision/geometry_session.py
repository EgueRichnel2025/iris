"""Versioned, lossless storage for geometric face-tracking sessions.

Session directories contain a JSON manifest and a compressed NumPy archive.
The archive stores raw MediaPipe observations as float32 and live reference
outputs as float64. It contains biometric data and must stay outside Git.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from iris.vision.camera_calibration import CameraProjection
from iris.vision.geometry_replay import GeometryReplayOutput, GeometryReplayProcessor

SESSION_SCHEMA_VERSION = 1
REFERENCE_WIDTH = 19


def sha256_file(path: str | Path) -> str | None:
    """Return a file SHA-256, or None when the optional file is unavailable."""
    file_path = Path(path)
    if not file_path.is_file():
        return None
    digest = hashlib.sha256()
    with file_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _package_version(distribution: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(distribution)
    except Exception:
        return None


def collect_environment_metadata(model_path: str | Path | None = None) -> dict[str, Any]:
    """Collect reproducibility metadata without requiring optional packages."""
    import cv2

    try:
        from PySide6 import __version__ as pyside_version
    except Exception:
        pyside_version = None
    try:
        import mediapipe

        mediapipe_version = getattr(mediapipe, "__version__", None)
    except Exception:
        mediapipe_version = _package_version("mediapipe")

    git_commit = None
    git_branch = None
    for parent in Path(__file__).resolve().parents:
        git_dir = parent / ".git"
        if not git_dir.exists():
            continue
        try:
            import subprocess

            git_commit = subprocess.check_output(
                ["git", "-C", str(parent), "rev-parse", "HEAD"], text=True
            ).strip()
            git_branch = subprocess.check_output(
                ["git", "-C", str(parent), "branch", "--show-current"], text=True
            ).strip()
        except Exception:
            pass
        break

    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": np.__version__,
        "opencv": cv2.__version__,
        "mediapipe": mediapipe_version,
        "pyside6": pyside_version,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "model_sha256": sha256_file(model_path) if model_path else None,
    }


def _projection_values(projection: CameraProjection) -> tuple[float, ...]:
    return (
        projection.focal_x_px,
        projection.focal_y_px,
        projection.principal_x_px,
        projection.principal_y_px,
        projection.reprojection_error_px,
    )


def _reference_vector(output: GeometryReplayOutput) -> np.ndarray:
    values = np.concatenate(
        (
            np.asarray(output.position_cm, dtype=np.float64).reshape(3),
            np.asarray(output.rotation_wxyz, dtype=np.float64).reshape(4),
            np.asarray([output.scale_scene_units], dtype=np.float64),
            np.asarray(output.left_temple_cm, dtype=np.float64).reshape(3),
            np.asarray(output.right_temple_cm, dtype=np.float64).reshape(3),
            np.asarray(_projection_values(output.projection), dtype=np.float64),
        )
    )
    if values.shape != (REFERENCE_WIDTH,) or not np.isfinite(values).all():
        raise ValueError("reference output must contain 19 finite float64 values")
    return values


@dataclass(frozen=True, slots=True)
class GeometrySession:
    """Loaded geometric session with exact raw dtypes and reference outputs."""

    metadata: Mapping[str, Any]
    frame_ids: np.ndarray
    timestamp_ms: np.ndarray
    t_capture_ns: np.ndarray
    t_inference_done_ns: np.ndarray
    face_present: np.ndarray
    landmarks_raw: np.ndarray
    face_matrices: np.ndarray
    reference_valid: np.ndarray
    reference_values: np.ndarray

    @property
    def frame_count(self) -> int:
        return int(self.frame_ids.shape[0])

    def replay(self):
        """Yield (frame_id, timestamp_ms, raw landmarks, matrix) in capture order."""
        for index in range(self.frame_count):
            if not self.face_present[index]:
                raw = matrix = None
            else:
                raw = self.landmarks_raw[index]
                matrix = (
                    self.face_matrices[index]
                    if np.isfinite(self.face_matrices[index]).all()
                    else None
                )
            yield int(self.frame_ids[index]), int(self.timestamp_ms[index]), raw, matrix


class GeometrySessionRecorder:
    """Accumulate one session and atomically persist it to a local directory."""

    def __init__(
        self,
        frame_width: int,
        frame_height: int,
        *,
        metadata: Mapping[str, Any] | None = None,
        model_path: str | Path | None = None,
        session_id: str | None = None,
        processing: Mapping[str, Any] | None = None,
    ) -> None:
        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("frame dimensions must be positive")
        self.session_id = session_id or str(uuid.uuid4())
        if not self.session_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in self.session_id):
            raise ValueError("session_id may contain only letters, digits, hyphens and underscores")
        self.frame_width = int(frame_width)
        self.frame_height = int(frame_height)
        self.metadata = dict(metadata or {})
        try:
            json.dumps(self.metadata)
        except (TypeError, ValueError) as exc:
            raise ValueError("session capture metadata must be JSON serializable") from exc
        self.processing = {
            "landmark_alpha": 0.65,
            "pose_alpha": 0.35,
            "projection_window_size": 12,
            "projection_min_samples": 3,
        }
        if processing:
            self.processing.update(dict(processing))
        if not 0.0 <= float(self.processing["landmark_alpha"]) <= 1.0:
            raise ValueError("landmark_alpha must be between 0 and 1")
        if not 0.0 <= float(self.processing["pose_alpha"]) <= 1.0:
            raise ValueError("pose_alpha must be between 0 and 1")
        window = int(self.processing["projection_window_size"])
        minimum = int(self.processing["projection_min_samples"])
        if window < 1 or minimum < 1 or minimum > window:
            raise ValueError("invalid projection calibrator window/minimum")
        self.environment = collect_environment_metadata(model_path)
        self._records: list[tuple] = []
        self._last_frame_id: int | None = None
        self._last_timestamp_ms: int | None = None

    def add_frame(
        self,
        frame_id: int,
        timestamp_ms: int,
        landmarks_raw: np.ndarray | None,
        face_matrix: np.ndarray | None,
        *,
        t_capture_ns: int,
        t_inference_done_ns: int,
        reference: GeometryReplayOutput | None = None,
    ) -> None:
        """Append one observation; raw arrays are copied without precision loss."""
        frame_id = int(frame_id)
        timestamp_ms = int(timestamp_ms)
        t_capture_ns = int(t_capture_ns)
        t_inference_done_ns = int(t_inference_done_ns)
        if self._last_frame_id is not None and frame_id <= self._last_frame_id:
            raise ValueError("frame_id must increase; gaps are allowed")
        if self._last_timestamp_ms is not None and timestamp_ms <= self._last_timestamp_ms:
            raise ValueError("timestamp_ms must increase")
        if t_capture_ns < 0 or t_inference_done_ns < t_capture_ns:
            raise ValueError("inference timestamp must be >= non-negative capture timestamp")

        if landmarks_raw is None:
            if face_matrix is not None:
                raise ValueError("face_matrix cannot exist without landmarks")
            raw = np.full((478, 3), np.nan, dtype=np.float32)
            matrix = np.full((4, 4), np.nan, dtype=np.float32)
            face_present = False
        else:
            raw = np.asarray(landmarks_raw)
            if raw.shape != (478, 3) or raw.dtype != np.float32:
                raise ValueError("landmarks_raw must be exactly shape (478, 3), dtype float32")
            if not np.isfinite(raw).all():
                raise ValueError("landmarks_raw must contain only finite values")
            raw = raw.copy()
            face_present = True
            if face_matrix is None:
                matrix = np.full((4, 4), np.nan, dtype=np.float32)
            else:
                matrix = np.asarray(face_matrix)
                if matrix.shape != (4, 4) or matrix.dtype != np.float32:
                    raise ValueError("face_matrix must be exactly shape (4, 4), dtype float32")
                if not np.isfinite(matrix).all():
                    raise ValueError("face_matrix must contain only finite values")
                matrix = matrix.copy()

        reference_valid = reference is not None
        reference_values = (
            _reference_vector(reference)
            if reference is not None
            else np.full((REFERENCE_WIDTH,), np.nan, dtype=np.float64)
        )
        if reference is not None and (
            reference.frame_id != frame_id or reference.timestamp_ms != timestamp_ms
        ):
            raise ValueError("reference frame identity must match the recorded input")

        self._records.append(
            (
                frame_id,
                timestamp_ms,
                t_capture_ns,
                t_inference_done_ns,
                face_present,
                raw,
                matrix,
                reference_valid,
                reference_values,
            )
        )
        self._last_frame_id = frame_id
        self._last_timestamp_ms = timestamp_ms

    def save(self, session_root: str | Path) -> Path:
        """Write session.json and frames.npz atomically into a new session folder."""
        if not self._records:
            raise ValueError("cannot save an empty geometry session")
        root = Path(session_root)
        root.mkdir(parents=True, exist_ok=True)
        destination = root / self.session_id
        if destination.exists():
            raise FileExistsError(destination)
        staging = root / f".{self.session_id}.tmp"
        if staging.exists():
            raise FileExistsError(staging)
        staging.mkdir()
        try:
            columns = list(zip(*self._records, strict=True))
            arrays = {
                "frame_ids": np.asarray(columns[0], dtype=np.int64),
                "timestamp_ms": np.asarray(columns[1], dtype=np.int64),
                "t_capture_ns": np.asarray(columns[2], dtype=np.int64),
                "t_inference_done_ns": np.asarray(columns[3], dtype=np.int64),
                "face_present": np.asarray(columns[4], dtype=np.bool_),
                "landmarks_raw": np.stack(columns[5]).astype(np.float32, copy=False),
                "face_matrices": np.stack(columns[6]).astype(np.float32, copy=False),
                "reference_valid": np.asarray(columns[7], dtype=np.bool_),
                "reference_values": np.stack(columns[8]).astype(np.float64, copy=False),
            }
            npz_path = staging / "frames.npz"
            np.savez_compressed(npz_path, **arrays)
            with npz_path.open("rb") as stream:
                os.fsync(stream.fileno())
            manifest = {
                "schema_version": SESSION_SCHEMA_VERSION,
                "session_id": self.session_id,
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "frame_count": len(self._records),
                "frame_width": self.frame_width,
                "frame_height": self.frame_height,
                "arrays_file": "frames.npz",
                "arrays_sha256": sha256_file(npz_path),
                "raw_dtype": "float32",
                "reference_dtype": "float64",
                "reference_columns": [
                    "position_x_cm", "position_y_cm", "position_z_cm",
                    "rotation_w", "rotation_x", "rotation_y", "rotation_z",
                    "scale_scene_units",
                    "left_temple_x_cm", "left_temple_y_cm", "left_temple_z_cm",
                    "right_temple_x_cm", "right_temple_y_cm", "right_temple_z_cm",
                    "projection_fx_px", "projection_fy_px", "projection_cx_px",
                    "projection_cy_px", "projection_reprojection_error_px",
                ],
                "environment": self.environment,
                "processing": self.processing,
                "capture": self.metadata,
            }
            manifest_path = staging / "session.json"
            manifest_path.write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            with manifest_path.open("rb") as stream:
                os.fsync(stream.fileno())
            staging.rename(destination)
        except Exception:
            import shutil

            shutil.rmtree(staging, ignore_errors=True)
            raise
        return destination


def load_geometry_session(session_dir: str | Path) -> GeometrySession:
    """Load and validate a versioned session without allowing pickle payloads."""
    directory = Path(session_dir)
    manifest_path = directory / "session.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    metadata = json.loads(manifest_path.read_text(encoding="utf-8"))
    if metadata.get("schema_version") != SESSION_SCHEMA_VERSION:
        raise ValueError(f"unsupported geometry session schema: {metadata.get('schema_version')}")
    arrays_path = directory / metadata.get("arrays_file", "frames.npz")
    expected_hash = metadata.get("arrays_sha256")
    actual_hash = sha256_file(arrays_path)
    if actual_hash is None or actual_hash != expected_hash:
        raise ValueError("session arrays SHA-256 mismatch")

    with np.load(arrays_path, allow_pickle=False) as archive:
        required = {
            "frame_ids", "timestamp_ms", "t_capture_ns", "t_inference_done_ns",
            "face_present", "landmarks_raw", "face_matrices", "reference_valid",
            "reference_values",
        }
        if set(archive.files) != required:
            raise ValueError("session archive has missing or unexpected arrays")
        arrays = {key: archive[key].copy() for key in required}

    count = int(metadata.get("frame_count", -1))
    expected_shapes = {
        "frame_ids": (count,), "timestamp_ms": (count,),
        "t_capture_ns": (count,), "t_inference_done_ns": (count,),
        "face_present": (count,), "landmarks_raw": (count, 478, 3),
        "face_matrices": (count, 4, 4), "reference_valid": (count,),
        "reference_values": (count, REFERENCE_WIDTH),
    }
    for key, shape in expected_shapes.items():
        if count < 0 or arrays[key].shape != shape:
            raise ValueError(f"invalid session array shape for {key}")
    if arrays["landmarks_raw"].dtype != np.float32 or arrays["face_matrices"].dtype != np.float32:
        raise ValueError("raw session arrays must retain float32 precision")
    if arrays["reference_values"].dtype != np.float64:
        raise ValueError("reference session array must retain float64 precision")
    if count and (
        np.any(np.diff(arrays["frame_ids"]) <= 0)
        or np.any(np.diff(arrays["timestamp_ms"]) <= 0)
    ):
        raise ValueError("session frame ids and timestamps must be strictly increasing")
    if np.any(arrays["t_inference_done_ns"] < arrays["t_capture_ns"]):
        raise ValueError("session contains invalid capture/inference timestamps")
    raw_missing = np.isnan(arrays["landmarks_raw"]).all(axis=(1, 2))
    if not np.array_equal(raw_missing, ~arrays["face_present"]):
        raise ValueError("face presence mask does not match raw landmark payload")
    if arrays["face_present"].any() and not np.isfinite(
        arrays["landmarks_raw"][arrays["face_present"]]
    ).all():
        raise ValueError("present-face landmarks must be entirely finite")
    matrix_missing = np.isnan(arrays["face_matrices"]).all(axis=(1, 2))
    matrix_finite = np.isfinite(arrays["face_matrices"]).all(axis=(1, 2))
    if not np.all(matrix_missing | matrix_finite):
        raise ValueError("face matrices must be fully finite or fully NaN")
    if np.any(matrix_finite & ~arrays["face_present"]):
        raise ValueError("a missing face cannot have a transformation matrix")
    if not np.array_equal(
        np.isnan(arrays["reference_values"]).all(axis=1), ~arrays["reference_valid"]
    ):
        raise ValueError("reference mask does not match reference payload")
    if arrays["reference_valid"].any() and not np.isfinite(
        arrays["reference_values"][arrays["reference_valid"]]
    ).all():
        raise ValueError("valid reference outputs must be entirely finite")
    return GeometrySession(metadata=metadata, **arrays)


@dataclass(frozen=True, slots=True)
class GeometrySessionComparison:
    """Compare per-frame pose presence and numerical values against live outputs."""

    frames_compared: int
    reference_frames: int
    mismatched_frames: tuple[int, ...]
    max_absolute_error: float
    tolerance: float
    dropped_input_frames: int

    @property
    def passed(self) -> bool:
        return (
            self.reference_frames > 0
            and not self.mismatched_frames
            and self.dropped_input_frames == 0
        )


def replay_geometry_session(session: GeometrySession) -> list[GeometryReplayOutput | None]:
    """Replay raw observations using the processing parameters in the manifest."""
    processing = session.metadata.get("processing", {})
    processor = GeometryReplayProcessor(
        int(session.metadata["frame_width"]),
        int(session.metadata["frame_height"]),
        landmark_alpha=float(processing.get("landmark_alpha", 0.65)),
        pose_alpha=float(processing.get("pose_alpha", 0.35)),
        projection_window_size=int(processing.get("projection_window_size", 12)),
        projection_min_samples=int(processing.get("projection_min_samples", 3)),
    )
    outputs = []
    for frame_id, timestamp_ms, raw, matrix in session.replay():
        outputs.append(processor.process_frame(frame_id, timestamp_ms, raw, matrix))
    return outputs


def compare_geometry_session(
    session: GeometrySession, *, tolerance: float = 1e-9
) -> GeometrySessionComparison:
    """Compare replay results to saved live references without using them as inputs."""
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")
    outputs = replay_geometry_session(session)
    mismatches: list[int] = []
    max_error = 0.0
    for index, output in enumerate(outputs):
        reference_valid = bool(session.reference_valid[index])
        replay_valid = output is not None

        # Presence is part of the live/replay contract: both paths must either
        # produce a pose for this frame or produce no pose for this frame.
        if reference_valid != replay_valid:
            mismatches.append(int(session.frame_ids[index]))
            continue
        if not reference_valid:
            continue

        actual = _reference_vector(output)
        expected = session.reference_values[index]
        error = float(np.max(np.abs(actual - expected)))
        max_error = max(max_error, error)
        if not np.isfinite(error) or error > tolerance:
            mismatches.append(int(session.frame_ids[index]))
    capture_metadata = session.metadata.get("capture", {})
    recording_metadata = (
        capture_metadata.get("recording", {})
        if isinstance(capture_metadata, Mapping)
        else {}
    )
    dropped_input_frames = int(recording_metadata.get("dropped_frames", 0))
    return GeometrySessionComparison(
        frames_compared=len(outputs),
        reference_frames=int(np.count_nonzero(session.reference_valid)),
        mismatched_frames=tuple(mismatches),
        max_absolute_error=max_error,
        tolerance=float(tolerance),
        dropped_input_frames=dropped_input_frames,
    )
