"""Bounded asynchronous ingestion for explicitly requested geometry sessions."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from queue import Full, Queue
from threading import Lock, Thread
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from iris.vision.geometry_replay import GeometryReplayOutput

_STOP = object()


class GeometrySessionCapture:
    """Copy per-frame geometry into a bounded worker queue, then save on stop.

    No camera or MediaPipe access happens here. The caller submits the raw
    observation and the reference returned by the actual live glasses view.
    Queue overflow drops that frame without blocking the camera/UI thread; the
    lost-frame count is written into the session manifest.
    """

    def __init__(
        self,
        session_root: str | Path,
        frame_width: int,
        frame_height: int,
        *,
        metadata: dict[str, Any] | None = None,
        model_path: str | Path | None = None,
        session_id: str | None = None,
        processing: dict[str, Any] | None = None,
        queue_capacity: int = 256,
    ) -> None:
        if queue_capacity < 1:
            raise ValueError("queue_capacity must be positive")
        self.session_root = Path(session_root)
        self.queue_capacity = int(queue_capacity)
        # Keep Qt Quick / MediaPipe-adjacent replay imports lazy so the desktop
        # camera UI remains importable when the optional 3D runtime is absent.
        from iris.vision.geometry_session import GeometrySessionRecorder

        self.recorder = GeometrySessionRecorder(
            frame_width,
            frame_height,
            metadata=metadata,
            model_path=model_path,
            session_id=session_id,
            processing=processing,
        )
        self._queue: Queue = Queue(maxsize=self.queue_capacity)
        self._lock = Lock()
        self._attempted_frames = 0
        self._accepted_frames = 0
        self._dropped_frames = 0
        self._dropped_frame_ids: list[int] = []
        self._written_frames = 0
        self._error: BaseException | None = None
        self._closed = False
        self._thread = Thread(
            target=self._writer_loop,
            name=f"iris-geometry-writer-{self.recorder.session_id}",
            daemon=True,
        )
        self._thread.start()

    @property
    def dropped_frames(self) -> int:
        with self._lock:
            return self._dropped_frames

    @property
    def written_frames(self) -> int:
        with self._lock:
            return self._written_frames

    def submit(
        self,
        frame_id: int,
        timestamp_ms: int,
        landmarks_raw: np.ndarray | None,
        face_matrix: np.ndarray | None,
        *,
        t_capture_ns: int,
        t_inference_done_ns: int,
        reference: GeometryReplayOutput | None = None,
    ) -> bool:
        """Queue one immutable snapshot; return False when the queue is full."""
        if self._closed:
            raise RuntimeError("geometry capture is already stopped")
        snapshot = (
            int(frame_id),
            int(timestamp_ms),
            None if landmarks_raw is None else np.asarray(landmarks_raw).copy(),
            None if face_matrix is None else np.asarray(face_matrix).copy(),
            int(t_capture_ns),
            int(t_inference_done_ns),
            self._copy_reference(reference),
        )
        with self._lock:
            self._attempted_frames += 1
        try:
            self._queue.put_nowait(snapshot)
        except Full:
            with self._lock:
                self._dropped_frames += 1
                self._dropped_frame_ids.append(int(frame_id))
            return False
        with self._lock:
            self._accepted_frames += 1
        return True

    @staticmethod
    def _copy_reference(
        reference: GeometryReplayOutput | None,
    ) -> GeometryReplayOutput | None:
        if reference is None:
            return None
        return replace(
            reference,
            position_cm=np.asarray(reference.position_cm, dtype=np.float64).copy(),
            rotation_wxyz=np.asarray(reference.rotation_wxyz, dtype=np.float64).copy(),
            left_temple_cm=np.asarray(reference.left_temple_cm, dtype=np.float64).copy(),
            right_temple_cm=np.asarray(reference.right_temple_cm, dtype=np.float64).copy(),
        )

    def _writer_loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                if self._error is not None:
                    continue
                try:
                    (
                        frame_id,
                        timestamp_ms,
                        landmarks_raw,
                        face_matrix,
                        t_capture_ns,
                        t_inference_done_ns,
                        reference,
                    ) = item
                    self.recorder.add_frame(
                        frame_id,
                        timestamp_ms,
                        landmarks_raw,
                        face_matrix,
                        t_capture_ns=t_capture_ns,
                        t_inference_done_ns=t_inference_done_ns,
                        reference=reference,
                    )
                except BaseException as exc:
                    self._error = exc
                else:
                    with self._lock:
                        self._written_frames += 1
            finally:
                self._queue.task_done()

    def stop_and_save(self) -> Path:
        """Drain the queue, persist one session, and return its directory."""
        if self._closed:
            raise RuntimeError("geometry capture has already been stopped")
        self._closed = True
        self._queue.put(_STOP)
        self._thread.join()
        if self._error is not None:
            raise RuntimeError("geometry session writer failed") from self._error

        with self._lock:
            recording_stats = {
                "queue_capacity": self.queue_capacity,
                "attempted_frames": self._attempted_frames,
                "accepted_frames": self._accepted_frames,
                "written_frames": self._written_frames,
                "dropped_frames": self._dropped_frames,
                "dropped_frame_ids": list(self._dropped_frame_ids),
            }
        self.recorder.metadata["recording"] = recording_stats
        return self.recorder.save(self.session_root)
