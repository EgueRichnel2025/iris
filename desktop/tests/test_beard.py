import numpy as np
import pytest

from iris.vision.beard import (
    BeardStyle,
    draw_beard,
    draw_goatee,
    draw_moustache,
)
from iris.vision.facial_hair_geometry import estimate_facial_hair_anchors


def face_landmarks():
    points = np.full((478, 3), 0.5, dtype=np.float32)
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
        375: (0.62, 0.67), 291: (0.60, 0.67),
    }
    upper_lip = {
        185: (0.42, 0.65), 40: (0.44, 0.642), 39: (0.46, 0.64),
        37: (0.48, 0.638), 0: (0.50, 0.638), 267: (0.52, 0.638),
        269: (0.54, 0.64), 270: (0.56, 0.642), 409: (0.58, 0.65),
    }
    nose = {
        98: (0.43, 0.50), 97: (0.46, 0.495), 2: (0.50, 0.49),
        326: (0.54, 0.495), 327: (0.57, 0.50),
    }
    lower_lip = {
        91: (0.43, 0.70), 181: (0.46, 0.715), 84: (0.48, 0.725),
        17: (0.50, 0.73), 314: (0.52, 0.725), 405: (0.54, 0.715),
        321: (0.57, 0.70),
    }
    chin = {
        149: (0.42, 0.86), 148: (0.47, 0.89), 152: (0.50, 0.92),
        377: (0.53, 0.89), 378: (0.58, 0.86),
    }
    for index, position in {
        **jaw, **mouth, **upper_lip, **nose, **lower_lip, **chin,
    }.items():
        points[index, :2] = position
    return points


def test_beard_follows_jaw_and_moustache_without_mutating_source():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    source = frame.copy()

    output = draw_beard(frame, face_landmarks())

    assert output.shape == frame.shape
    assert output.dtype == np.uint8
    assert not np.array_equal(output, source)
    np.testing.assert_array_equal(frame, source)
    # Forehead remains clear while the chin receives the beard overlay.
    np.testing.assert_array_equal(output[70, 160], source[70, 160])
    assert not np.array_equal(output[210, 160], source[210, 160])
    # Lip movement area is cut out of the beard mask.
    np.testing.assert_array_equal(output[168, 160], source[168, 160])


def test_beard_returns_a_copy_when_no_face_is_detected():
    frame = np.zeros((120, 160, 3), dtype=np.uint8)

    output = draw_beard(frame, np.full((478, 3), 0.5, dtype=np.float32))

    assert output is not frame
    np.testing.assert_array_equal(output, frame)


def test_beard_rejects_incomplete_or_non_finite_landmarks():
    frame = np.zeros((120, 160, 3), dtype=np.uint8)

    with pytest.raises(ValueError, match="455"):
        draw_beard(frame, np.zeros((400, 3), dtype=np.float32))

    landmarks = face_landmarks()
    landmarks[234, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        draw_beard(frame, landmarks)


def test_beard_style_validates_opacity_and_texture_strength():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    with pytest.raises(ValueError, match="opacity"):
        draw_beard(frame, face_landmarks(), style=BeardStyle(opacity=1.5))

    with pytest.raises(ValueError, match="texture_strength"):
        draw_beard(
            frame,
            face_landmarks(),
            style=BeardStyle(texture_strength=1.5),
        )


def test_beard_texture_is_stable_for_identical_consecutive_frames():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()

    first = draw_beard(frame, landmarks)
    second = draw_beard(frame, landmarks)

    np.testing.assert_array_equal(first, second)


def test_beard_does_not_cover_the_nose():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()
    landmarks[4, :2] = (0.50, 0.47)

    output = draw_beard(frame, landmarks)

    np.testing.assert_array_equal(output[110, 160], frame[110, 160])


def test_beard_tracks_a_changed_face_pose_without_mutating_the_frame():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()
    turned_landmarks = landmarks.copy()
    turned_landmarks[61, 0] += 0.025
    turned_landmarks[291, 0] -= 0.015
    turned_landmarks[17, 1] += 0.012
    turned_landmarks[152, 0] += 0.018
    turned_landmarks[152, 1] += 0.008

    front = draw_beard(frame, landmarks)
    turned = draw_beard(frame, turned_landmarks)

    assert front.shape == turned.shape == frame.shape
    assert np.isfinite(turned).all()
    assert not np.array_equal(front, turned)
    np.testing.assert_array_equal(
        frame, np.full_like(frame, (150, 170, 190))
    )



def test_moustache_only_changes_the_area_above_the_upper_lip():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()

    output = draw_moustache(frame, landmarks)

    assert not np.array_equal(output[140:165, 105:215], frame[140:165, 105:215])
    np.testing.assert_array_equal(output[158:165, 140:180], frame[158:165, 140:180])
    np.testing.assert_array_equal(output[180:225, 130:190], frame[180:225, 130:190])
    np.testing.assert_array_equal(output[175:205, 75:105], frame[175:205, 75:105])


def test_moustache_preserves_the_detected_upper_lip_boundary():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()

    output = draw_moustache(frame, landmarks)

    upper_lip_x = int(round(float(landmarks[0, 0]) * frame.shape[1]))
    upper_lip_y = int(round(float(landmarks[0, 1]) * frame.shape[0]))
    np.testing.assert_array_equal(
        output[upper_lip_y, upper_lip_x],
        frame[upper_lip_y, upper_lip_x],
    )


def test_goatee_only_changes_the_center_of_the_chin():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()

    output = draw_goatee(frame, landmarks)

    assert not np.array_equal(output[175:225, 125:195], frame[175:225, 125:195])
    np.testing.assert_array_equal(output[140:165, 105:215], frame[140:165, 105:215])
    np.testing.assert_array_equal(output[158:165, 140:180], frame[158:165, 140:180])
    np.testing.assert_array_equal(output[175:205, 75:105], frame[175:205, 75:105])


def test_combined_filter_keeps_moustache_and_goatee_as_two_distinct_patches():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()
    anchors = estimate_facial_hair_anchors(landmarks, 320, 240)

    output = draw_beard(frame, landmarks)

    for x, y in anchors.moustache:
        assert 0 <= x < frame.shape[1] and 0 <= y < frame.shape[0]
    for x, y in anchors.goatee:
        assert 0 <= x < frame.shape[1] and 0 <= y < frame.shape[0]

    assert not np.array_equal(output[140:165, 105:215], frame[140:165, 105:215])
    assert not np.array_equal(output[175:225, 125:195], frame[175:225, 125:195])
    np.testing.assert_array_equal(output[158:165, 140:180], frame[158:165, 140:180])
    np.testing.assert_array_equal(frame, np.full_like(frame, (150, 170, 190)))



def test_facial_hair_uses_reference_fibres_not_flat_white_patches():
    frame = np.full((240, 320, 3), (150, 170, 190), dtype=np.uint8)
    landmarks = face_landmarks()

    for render, region in (
        (draw_moustache, (slice(130, 175), slice(95, 225))),
        (draw_goatee, (slice(165, 230), slice(120, 200))),
    ):
        output = render(frame, landmarks)
        changed = np.any(output != frame, axis=2)[region]
        unique_colors = np.unique(output[region].reshape(-1, 3), axis=0)

        assert 0.02 < float(changed.mean()) < 0.85
        assert len(unique_colors) > 100
