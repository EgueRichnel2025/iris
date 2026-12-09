import numpy as np
import pytest

from iris.qt_quick_glasses import decompose_face_transform


def test_decompose_identity_face_transform_returns_expected_pose():
    position, rotation = decompose_face_transform(np.eye(4, dtype=np.float32))
    assert position.x() == pytest.approx(0.0)
    assert position.y() == pytest.approx(0.0)
    assert position.z() == pytest.approx(0.0)
    assert rotation.x() == pytest.approx(0.0, abs=1e-4)
    assert rotation.y() == pytest.approx(0.0, abs=1e-4)
    assert rotation.z() == pytest.approx(0.0, abs=1e-4)


def test_decompose_face_transform_preserves_mediapipe_translation():
    matrix = np.eye(4, dtype=np.float32)
    matrix[:3, 3] = (2.5, -8.4, -26.4)
    position, _ = decompose_face_transform(matrix)
    assert position.x() == pytest.approx(2.5)
    assert position.y() == pytest.approx(-8.4)
    assert position.z() == pytest.approx(-26.4)


def test_decompose_face_transform_converts_yaw_rotation():
    angle = np.deg2rad(25.0)
    matrix = np.eye(4, dtype=np.float32)
    matrix[:3, :3] = [
        [np.cos(angle), 0.0, np.sin(angle)],
        [0.0, 1.0, 0.0],
        [-np.sin(angle), 0.0, np.cos(angle)],
    ]
    _, rotation = decompose_face_transform(matrix)
    assert abs(rotation.y()) == pytest.approx(25.0, abs=0.2)


def test_decompose_face_transform_rejects_degenerate_rotation():
    matrix = np.eye(4, dtype=np.float32)
    matrix[:3, :3] = 0.0
    with pytest.raises(ValueError, match="degenerate scale"):
        decompose_face_transform(matrix)



def test_glasses_pose_smoothing_interpolates_translation_and_rotation():
    from iris.qt_quick_glasses import FacePoseSmoother

    smoother = FacePoseSmoother(alpha=0.35)
    first = np.eye(4, dtype=np.float32)
    first[:3, 3] = (0.0, -0.36, -33.17)
    smoother.update(first)

    second = np.eye(4, dtype=np.float32)
    second[:3, 3] = (10.0, 3.64, -23.17)
    position, rotation = smoother.update(second)

    assert position.x() == pytest.approx(3.5)
    assert position.y() == pytest.approx(2.139991)
    assert position.z() == pytest.approx(-26.496578, abs=1e-5)
    assert rotation.toEulerAngles().y() == pytest.approx(0.0, abs=0.3)


def test_glasses_pose_smoothing_resets_when_face_is_lost():
    from iris.qt_quick_glasses import FacePoseSmoother

    smoother = FacePoseSmoother()
    smoother.update(np.eye(4, dtype=np.float32))
    assert smoother.position is not None
    assert smoother.rotation is not None
    assert smoother.update(None) is None
    assert smoother.position is None
    assert smoother.rotation is None


def test_glasses_scale_matches_calibrated_front_frame_width():
    from iris.qt_quick_glasses import GLASSES_MODEL_SCALE_PERCENT

    model_front_width_m = 0.134
    effective_width_cm = model_front_width_m * GLASSES_MODEL_SCALE_PERCENT
    assert GLASSES_MODEL_SCALE_PERCENT == pytest.approx(68.0)
    assert effective_width_cm == pytest.approx(9.112)


def test_live_glasses_binding_returns_exact_displayed_pose_reference(monkeypatch):
    from PySide6.QtGui import QQuaternion, QVector3D

    import iris.qt_quick_glasses as quick_glasses
    from iris.qt_quick_glasses import GlassesQuickView
    from iris.vision.camera_calibration import CameraProjection
    from iris.vision.geometry_replay import GeometryReplayOutput

    class FakeRoot:
        def __init__(self):
            self.properties = {}

        def setProperty(self, name, value):
            self.properties[name] = value

    class FakeView:
        def __init__(self):
            self.root = FakeRoot()

        def rootObject(self):
            return self.root

    position = QVector3D(1.0, 2.0, 3.0)
    rotation = QQuaternion(1.0, 0.0, 0.0, 0.0)
    temples = {"left": QVector3D(-4.0, 1.0, 30.0), "right": QVector3D(4.0, 1.0, 30.0)}
    monkeypatch.setattr(
        quick_glasses,
        "compute_smoothed_glasses_pose",
        lambda *_args: (position, rotation, 88.0, temples),
    )
    view = FakeView()
    view._pose_smoother = object()
    projection = CameraProjection(360.0, 361.0, 320.0, 240.0, 640, 480, 0.1)

    reference = GlassesQuickView.set_face_binding(
        view,
        np.zeros((478, 3), dtype=np.float32),
        np.eye(4, dtype=np.float32),
        projection,
        frame_id=7,
        timestamp_ms=123,
    )

    assert isinstance(reference, GeometryReplayOutput)
    assert (reference.frame_id, reference.timestamp_ms) == (7, 123)
    np.testing.assert_array_equal(reference.position_cm, [1.0, 2.0, 3.0])
    np.testing.assert_array_equal(reference.rotation_wxyz, [1.0, 0.0, 0.0, 0.0])
    np.testing.assert_array_equal(reference.left_temple_cm, [-4.0, 1.0, 30.0])
    np.testing.assert_array_equal(reference.right_temple_cm, [4.0, 1.0, 30.0])
    assert reference.scale_scene_units == 88.0
    assert reference.projection is projection
    assert view.root.properties["hasFace"] is True


def test_split_temples_are_positioned_at_the_front_frames_mechanical_hinges():
    from PySide6.QtGui import QQuaternion, QVector3D

    from iris.qt_quick_glasses import compute_glasses_hinge_positions

    frame_position = QVector3D(10.0, 20.0, -30.0)
    hinges = compute_glasses_hinge_positions(
        frame_position, QQuaternion(1.0, 0.0, 0.0, 0.0), 100.0
    )

    assert (hinges["left"].x(), hinges["left"].y(), hinges["left"].z()) == pytest.approx(
        (4.0, 24.9, -30.0)
    )
    assert (hinges["right"].x(), hinges["right"].y(), hinges["right"].z()) == pytest.approx(
        (16.0, 24.9, -30.0)
    )


def test_split_temples_follow_the_smoothed_front_frame_rotation():
    from PySide6.QtGui import QQuaternion, QVector3D

    from iris.qt_quick_glasses import compute_glasses_hinge_positions

    yaw_90 = QQuaternion.fromAxisAndAngle(QVector3D(0.0, 1.0, 0.0), 90.0)
    hinges = compute_glasses_hinge_positions(
        QVector3D(10.0, 20.0, -30.0), yaw_90, 100.0
    )

    assert (hinges["left"].x(), hinges["left"].y(), hinges["left"].z()) == pytest.approx(
        (10.0, 24.9, -24.0), abs=1e-5
    )
    assert (hinges["right"].x(), hinges["right"].y(), hinges["right"].z()) == pytest.approx(
        (10.0, 24.9, -36.0), abs=1e-5
    )


def test_split_temple_hinge_positions_reject_non_positive_scale():
    from PySide6.QtGui import QQuaternion, QVector3D

    from iris.qt_quick_glasses import compute_glasses_hinge_positions

    with pytest.raises(ValueError, match="positive scale"):
        compute_glasses_hinge_positions(
            QVector3D(), QQuaternion(1.0, 0.0, 0.0, 0.0), 0.0
        )



def test_quick_view_uses_one_complete_glasses_asset_not_three_loaders():
    from pathlib import Path

    import iris.qt_quick_glasses as quick_glasses

    qml = (
        Path(quick_glasses.__file__).resolve().parent
        / "ui"
        / "qml"
        / "glasses_view.qml"
    ).read_text()
    implementation = Path(quick_glasses.__file__).read_text()

    assert qml.count("RuntimeLoader {") == 1
    assert "leftTempleSource" not in qml
    assert "rightTempleSource" not in qml
    assert 'rectangular-acetate-glasses.glb' in implementation
    assert 'rectangular-acetate-glasses-front.glb' not in implementation
