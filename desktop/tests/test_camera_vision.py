from types import SimpleNamespace

import numpy as np

from iris import camera as camera_module
from iris.camera import CameraThread


class FakeCapture:
    def __init__(self, *_args):
        self.frames = [
            np.zeros((32, 48, 3), dtype=np.uint8),
            np.zeros((32, 48, 3), dtype=np.uint8),
        ]
        self.released = False

    def isOpened(self):
        return True

    def set(self, *_args):
        return True

    def read(self):
        if self.frames:
            return True, self.frames.pop(0)
        return False, None

    def release(self):
        self.released = True


class FakePoseEstimator:
    def __init__(self, error=None):
        self.error = error
        self.calls = []

    def estimate(self, landmarks, width, height):
        self.calls.append((landmarks, width, height))
        if self.error:
            raise self.error
        return SimpleNamespace(yaw=12.0, pitch=-4.0, roll=3.0)


class FakeVisionPipeline:
    def __init__(self):
        self.opened = False
        self.closed = False
        self.timestamps = []
        self.reset_count = 0
        self.events = []

    def reset(self):
        self.reset_count += 1
        self.events.append("reset")

    def open(self):
        self.opened = True

    def process(self, frame, timestamp_ms):
        self.events.append("process")
        self.timestamps.append(timestamp_ms)
        landmarks = np.zeros((478, 3), dtype=np.float32)
        landmarks[:, :2] = 0.5
        return SimpleNamespace(face_count=1, smoothed_faces=(landmarks,))

    def close(self):
        self.closed = True


def test_camera_exposes_capture_metadata_readiness():
    camera = CameraThread(
        vision_pipeline=FakeVisionPipeline(), pose_estimator=FakePoseEstimator()
    )

    assert camera.capture_metadata_ready is False
    camera._capture_metadata = {"camera": {"actual_width": 640, "actual_height": 480}}
    assert camera.capture_metadata_ready is True


def test_camera_thread_runs_face_pipeline_and_releases_resources(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(camera_module.time, "monotonic_ns", iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__)

    pose_estimator = FakePoseEstimator()
    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=pose_estimator)
    detected_counts = []
    poses = []
    geometry_packets = []
    legacy_bindings = []
    camera.geometry_frame_ready.connect(geometry_packets.append)
    camera.face_binding_updated.connect(legacy_bindings.append)
    camera.face_count_updated.connect(detected_counts.append)
    camera.head_pose_updated.connect(lambda yaw, pitch, roll: poses.append((yaw, pitch, roll)))

    camera.run()

    assert pipeline.opened
    assert pipeline.closed
    assert capture.released
    assert pipeline.timestamps == [1, 2]
    assert detected_counts == [1, 1]
    assert poses == [(12.0, -4.0, 3.0), (12.0, -4.0, 3.0)]
    assert len(pose_estimator.calls) == 2
    assert geometry_packets == []
    assert legacy_bindings == [None, None]
    assert camera._capture_metadata["camera"]["actual_width"] == 48
    assert camera._capture_metadata["camera"]["actual_height"] == 32


def test_camera_applies_beard_to_preview_and_capture_frames(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(camera_module, "enhance_camera_lighting", lambda frame: frame)
    monkeypatch.setattr(
        camera_module.time,
        "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )
    applied = []

    def fake_beard(frame, accessory, faces):
        applied.append((accessory, len(faces)))
        output = frame.copy()
        output[0, 0] = (10, 20, 30)
        return output

    monkeypatch.setattr(camera_module, "apply_accessory", fake_beard)
    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=FakePoseEstimator())
    camera.set_accessory("beard")
    captured = []
    camera.raw_frame_ready.connect(captured.append)

    camera.run()

    assert applied == [("beard", 1), ("beard", 1)]
    assert len(captured) == 2
    assert all(tuple(frame[0, 0]) == (10, 20, 30) for frame in captured)


def test_camera_keeps_3d_glasses_out_of_the_2d_accessory_renderer(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time,
        "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )
    calls = []
    monkeypatch.setattr(
        camera_module, "apply_accessory",
        lambda *args: calls.append(args) or args[0],
    )
    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=FakePoseEstimator())
    camera.set_accessory("glasses")

    camera.run()

    assert calls == []


def test_camera_keeps_running_when_vision_initialization_fails(monkeypatch):
    capture = FakeCapture()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)

    class BrokenPipeline:
        def open(self):
            raise RuntimeError("model unavailable")

    camera = CameraThread(vision_pipeline=BrokenPipeline())
    errors = []
    camera.vision_error.connect(errors.append)

    camera.run()

    assert capture.released
    assert len(errors) == 1
    assert "model unavailable" in errors[0]



def test_pose_failure_does_not_stop_face_detection(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    pose_estimator = FakePoseEstimator(error=RuntimeError("unstable geometry"))
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time,
        "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )

    camera = CameraThread(
        vision_pipeline=pipeline,
        pose_estimator=pose_estimator,
    )
    detected_counts = []
    poses = []
    errors = []
    camera.face_count_updated.connect(detected_counts.append)
    camera.head_pose_updated.connect(
        lambda yaw, pitch, roll: poses.append((yaw, pitch, roll))
    )
    camera.vision_error.connect(errors.append)

    camera.run()

    assert pipeline.closed
    assert capture.released
    assert detected_counts == [1, 1]
    assert poses == [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
    assert len(errors) == 2
    assert all("Estimation de pose" in error for error in errors)



def test_camera_resets_pose_when_face_disappears(monkeypatch):
    capture = FakeCapture()

    class NoFacePipeline(FakeVisionPipeline):
        def process(self, frame, timestamp_ms):
            self.timestamps.append(timestamp_ms)
            return SimpleNamespace(face_count=0, smoothed_faces=())

    pipeline = NoFacePipeline()
    pose_estimator = FakePoseEstimator()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time,
        "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )

    camera = CameraThread(
        vision_pipeline=pipeline,
        pose_estimator=pose_estimator,
    )
    detected_counts = []
    poses = []
    camera.face_count_updated.connect(detected_counts.append)
    camera.head_pose_updated.connect(
        lambda yaw, pitch, roll: poses.append((yaw, pitch, roll))
    )

    camera.run()

    assert detected_counts == [0, 0]
    assert poses == [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
    assert pose_estimator.calls == []
    assert pipeline.closed
    assert capture.released
def test_camera_skips_legacy_glasses_overlay_for_qt_quick_3d(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    applied = []
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time, "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )
    monkeypatch.setattr(
        camera_module,
        "apply_accessory",
        lambda frame, accessory, faces: (
            applied.append((accessory, len(faces))) or frame.copy()
        ),
    )

    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=FakePoseEstimator())
    camera.set_accessory("glasses")
    camera.run()

    assert applied == []
    assert pipeline.closed
    assert capture.released


def test_camera_emits_face_transform_for_gui_thread(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    matrix = np.eye(4, dtype=np.float32)
    matrix[2, 3] = -25.0
    pipeline.process = lambda frame, timestamp_ms: SimpleNamespace(
        face_count=1,
        smoothed_faces=(np.zeros((478, 3), dtype=np.float32),),
        facial_transformation_matrices=(matrix,),
    )
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time, "monotonic_ns",
        iter([1_000_000, 1_100_000, 2_000_000, 2_100_000]).__next__,
    )
    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=FakePoseEstimator())
    transforms = []
    video_frames = []
    camera.face_transform_updated.connect(transforms.append)
    camera.video_frame_ready.connect(video_frames.append)

    camera.run()

    assert len(transforms) == 2
    np.testing.assert_array_equal(transforms[0], matrix)
    assert transforms[0] is not matrix
    assert len(video_frames) == 2
    assert video_frames[0].ndim == 3 and video_frames[0].shape[2] == 3
    assert video_frames[0].dtype == np.uint8


def test_camera_emits_geometry_packets_with_monotonic_identity_and_timings(monkeypatch):
    capture = FakeCapture()
    pipeline = FakeVisionPipeline()
    raw = np.full((478, 3), 0.25, dtype=np.float32)
    smoothed = np.full((478, 3), 0.3, dtype=np.float32)

    def process_geometry_frame(frame, timestamp_ms):
        pipeline.events.append("process")
        pipeline.timestamps.append(timestamp_ms)
        return SimpleNamespace(
            timestamp_ms=timestamp_ms,
            faces=(raw,),
            smoothed_faces=(smoothed,),
            facial_transformation_matrices=(),
            face_count=1,
        )
    pipeline.process = process_geometry_frame
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", lambda *_args: capture)
    monkeypatch.setattr(
        camera_module.time,
        "monotonic_ns",
        iter([1_000_000, 1_100_000, 1_050_000, 1_200_000]).__next__,
    )

    camera = CameraThread(vision_pipeline=pipeline, pose_estimator=FakePoseEstimator())
    camera.set_geometry_stream_enabled(True)
    packets = []
    camera.geometry_frame_ready.connect(packets.append)
    camera.run()

    assert pipeline.reset_count == 1
    assert pipeline.events == ["reset", "process", "process"]
    assert [packet.frame_id for packet in packets] == [0, 1]
    assert [packet.timestamp_ms for packet in packets] == [1, 2]
    assert [packet.t_capture_ns for packet in packets] == [1_000_000, 1_050_000]
    assert [packet.t_inference_done_ns for packet in packets] == [1_100_000, 1_200_000]
    assert all(packet.frame_width == 48 and packet.frame_height == 32 for packet in packets)
    assert all(packet.landmarks_raw.dtype == np.float32 for packet in packets)
    np.testing.assert_array_equal(packets[0].landmarks_raw, raw)
    assert all(packet.face_matrix is None for packet in packets)
    assert all(packet.reset_binding for packet in packets)
    assert packets[0].capture_metadata["camera"]["actual_width"] == 48
    assert packets[0].capture_metadata["camera"]["actual_height"] == 32
