import numpy as np
import pytest

from iris.vision.face_transform import (
    GLB_METERS_TO_MEDIAPIPE_CENTIMETERS,
    build_face_actor_matrix,
)


def test_identity_face_pose_converts_glb_meters_to_centimeters():
    result = build_face_actor_matrix(np.eye(4))

    np.testing.assert_allclose(
        result,
        np.diag([100.0, 100.0, 100.0, 1.0]),
    )


def test_face_translation_is_preserved_after_model_unit_conversion():
    face = np.eye(4)
    face[:3, 3] = (2.5, -8.4, -26.4)

    result = build_face_actor_matrix(face)

    np.testing.assert_allclose(result[:3, 3], face[:3, 3])
    np.testing.assert_allclose(np.linalg.norm(result[:3, 0]), 100.0)


def test_face_rotation_is_applied_to_scaled_model_axes():
    face = np.eye(4)
    face[:3, :3] = np.array(
        [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    )

    result = build_face_actor_matrix(face)

    np.testing.assert_allclose(result[:3, :3], face[:3, :3] * 100.0)


def test_custom_model_unit_scale_is_supported():
    result = build_face_actor_matrix(np.eye(4), model_to_centimeters=1.0)

    np.testing.assert_allclose(result, np.eye(4))


@pytest.mark.parametrize(
    "matrix",
    [np.eye(3), np.zeros((4, 4)), np.full((4, 4), np.nan)],
)
def test_invalid_face_matrices_are_rejected(matrix):
    with pytest.raises(ValueError):
        build_face_actor_matrix(matrix)


@pytest.mark.parametrize("scale", [0.0, -1.0, np.inf, np.nan])
def test_invalid_model_unit_scales_are_rejected(scale):
    with pytest.raises(ValueError, match="model_to_centimeters"):
        build_face_actor_matrix(np.eye(4), model_to_centimeters=scale)


def test_non_affine_face_matrix_is_rejected():
    matrix = np.eye(4)
    matrix[3, 0] = 1.0

    with pytest.raises(ValueError, match="affine"):
        build_face_actor_matrix(matrix)


def test_glb_unit_conversion_constant_matches_meter_to_centimeter_ratio():
    assert GLB_METERS_TO_MEDIAPIPE_CENTIMETERS == 100.0


def test_apply_face_transform_updates_vtk_actor_without_rendering_uninitialized_widget(monkeypatch):
    import sys
    from types import ModuleType, SimpleNamespace

    class FakeVtkMatrix4x4:
        def __init__(self):
            self.elements = np.zeros((4, 4), dtype=float)

        def SetElement(self, row, column, value):
            self.elements[row, column] = value

        def GetElement(self, row, column):
            return self.elements[row, column]

    vtk_package = ModuleType("vtkmodules")
    vtk_package.__path__ = []
    vtk_common_math = ModuleType("vtkmodules.vtkCommonMath")
    vtk_common_math.vtkMatrix4x4 = FakeVtkMatrix4x4
    monkeypatch.setitem(sys.modules, "vtkmodules", vtk_package)
    monkeypatch.setitem(sys.modules, "vtkmodules.vtkCommonMath", vtk_common_math)

    from iris.vision.face_transform import apply_face_transform

    class Actor:
        matrix = None

        def SetUserMatrix(self, matrix):
            self.matrix = matrix

    class Widget:
        def GetRenderWindow(self):
            raise AssertionError("an uninitialized widget must not be rendered")

    actor = Actor()
    scene = SimpleNamespace(actor=actor, widget=Widget(), initialized=False)
    face = np.eye(4)
    face[:3, 3] = (1.0, 2.0, -30.0)

    apply_face_transform(scene, face)

    assert actor.matrix is not None
    np.testing.assert_allclose(
        [[actor.matrix.GetElement(r, c) for c in range(4)] for r in range(4)],
        build_face_actor_matrix(face),
    )



def test_glb_front_frame_center_aligns_with_canonical_eye_midpoint():
    from iris.vision.face_transform import (
        CANONICAL_EYE_CENTER_CM,
        GLASSES_MODEL_ANCHOR_CM,
        GLASSES_MODEL_SCALE_PERCENT,
        GLB_FRONT_FRAME_CENTER_METERS,
        GLB_METERS_TO_MEDIAPIPE_CENTIMETERS,
    )

    scaled_frame_center = (
        GLB_FRONT_FRAME_CENTER_METERS
        * GLB_METERS_TO_MEDIAPIPE_CENTIMETERS
        * (GLASSES_MODEL_SCALE_PERCENT / 100.0)
    )
    np.testing.assert_allclose(
        GLASSES_MODEL_ANCHOR_CM + scaled_frame_center,
        CANONICAL_EYE_CENTER_CM,
        atol=1e-8,
    )


def test_glasses_anchor_is_offset_from_face_origin_to_eye_plane():
    from iris.vision.face_transform import face_model_anchor_position

    face = np.eye(4)
    face[:3, 3] = (4.0, -8.0, -30.0)
    result = face_model_anchor_position(face)

    np.testing.assert_allclose(result, (4.0, -6.900009, -26.826578), atol=1e-8)


def test_glasses_anchor_offset_rotates_with_head_pitch_and_yaw():
    from iris.vision.face_transform import face_model_anchor_position

    face = np.eye(4)
    yaw = np.deg2rad(35.0)
    pitch = np.deg2rad(-20.0)
    ry = np.array([[np.cos(yaw), 0, np.sin(yaw)], [0, 1, 0], [-np.sin(yaw), 0, np.cos(yaw)]])
    rx = np.array([[1, 0, 0], [0, np.cos(pitch), -np.sin(pitch)], [0, np.sin(pitch), np.cos(pitch)]])
    face[:3, :3] = ry @ rx
    face[:3, 3] = (2.0, 3.0, -30.0)

    expected = face[:3, :3] @ np.array([0.0, 1.099991, 3.173422]) + face[:3, 3]
    np.testing.assert_allclose(face_model_anchor_position(face), expected)
    assert not np.allclose(expected, face[:3, 3])
