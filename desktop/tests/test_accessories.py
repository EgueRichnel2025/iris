import numpy as np
import pytest

from iris.accessories import ACCESSORIES, apply_accessory


def face_landmarks():
    points = np.full((478, 3), 0.5, dtype=np.float32)
    points[33] = (0.35, 0.42, 0.0)
    points[133] = (0.45, 0.42, 0.0)
    points[263] = (0.65, 0.42, 0.0)
    points[362] = (0.55, 0.42, 0.0)
    jaw = {
        234: (0.18, 0.52), 93: (0.22, 0.61), 132: (0.27, 0.69),
        58: (0.31, 0.74), 172: (0.36, 0.78), 136: (0.41, 0.82),
        150: (0.45, 0.85), 149: (0.48, 0.88), 176: (0.49, 0.90),
        148: (0.495, 0.91), 152: (0.50, 0.92), 377: (0.505, 0.91),
        400: (0.51, 0.90), 378: (0.52, 0.88), 379: (0.55, 0.85),
        365: (0.59, 0.82), 397: (0.64, 0.78), 288: (0.69, 0.74),
        361: (0.73, 0.69), 323: (0.78, 0.61), 454: (0.82, 0.52),
    }
    mouth = {
        61: (0.40, 0.67), 146: (0.42, 0.69), 91: (0.45, 0.70),
        181: (0.48, 0.705), 84: (0.50, 0.705), 17: (0.52, 0.705),
        314: (0.54, 0.705), 405: (0.57, 0.70), 321: (0.60, 0.69),
        375: (0.62, 0.67), 291: (0.60, 0.67), 185: (0.42, 0.65),
        40: (0.44, 0.642), 39: (0.46, 0.64), 37: (0.48, 0.638),
        0: (0.50, 0.638), 267: (0.52, 0.638), 269: (0.54, 0.64),
        270: (0.56, 0.642), 409: (0.58, 0.65),
    }
    nose = {
        98: (0.43, 0.50), 2: (0.50, 0.49), 327: (0.57, 0.50),
    }
    lower_lip = {
        91: (0.43, 0.70), 181: (0.46, 0.715), 84: (0.48, 0.725),
        17: (0.50, 0.73), 314: (0.52, 0.725), 405: (0.54, 0.715),
        321: (0.57, 0.70),
    }
    chin = {
        176: (0.44, 0.85), 148: (0.47, 0.89), 152: (0.50, 0.92),
        377: (0.53, 0.89), 400: (0.56, 0.85),
    }
    for index, position in {**jaw, **mouth, **nose, **lower_lip, **chin}.items():
        points[index, :2] = position
    return points


def test_accessory_catalog_contains_none_glasses_and_beard():
    assert ACCESSORIES == (
        ("none", "Aucun accessoire"),
        ("glasses", "Lunettes"),
        ("beard", "Moustache + bouc"),
    )


def test_none_accessory_returns_an_independent_frame_copy():
    frame = np.zeros((100, 160, 3), dtype=np.uint8)

    output = apply_accessory(frame, "none", (face_landmarks(),))

    assert output is not frame
    np.testing.assert_array_equal(output, frame)


def test_glasses_accessory_is_rendered_when_face_is_available():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    output = apply_accessory(frame, "glasses", (face_landmarks(),))

    assert np.count_nonzero(output) > 0
    assert np.count_nonzero(frame) == 0


def test_glasses_are_not_rendered_without_a_face():
    frame = np.zeros((100, 160, 3), dtype=np.uint8)

    output = apply_accessory(frame, "glasses", ())

    np.testing.assert_array_equal(output, frame)


def test_beard_accessory_is_rendered_when_face_is_available():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)

    output = apply_accessory(frame, "beard", (face_landmarks(),))

    assert not np.array_equal(output, frame)
    np.testing.assert_array_equal(frame, np.full_like(frame, (150, 170, 190)))


def test_beard_is_not_rendered_without_a_face():
    frame = np.zeros((100, 160, 3), dtype=np.uint8)

    output = apply_accessory(frame, "beard", ())

    np.testing.assert_array_equal(output, frame)


def test_unknown_accessory_is_rejected():
    with pytest.raises(ValueError, match="Unknown accessory"):
        apply_accessory(np.zeros((10, 10, 3), dtype=np.uint8), "hat", ())
