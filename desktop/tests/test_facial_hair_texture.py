import numpy as np
import pytest

from iris.vision.facial_hair_texture import canonical_facial_hair_texture


@pytest.mark.parametrize(
    ("kind", "shape"),
    (
        ("moustache", (45, 140)),
        ("goatee", (85, 135)),
    ),
)
def test_reference_facial_hair_texture_has_soft_transparent_pixels(kind, shape):
    texture = canonical_facial_hair_texture(kind)

    assert texture.image.shape == (*shape, 3)
    assert texture.alpha.shape == shape
    assert texture.mask.shape == shape
    assert texture.image.dtype == np.uint8
    assert texture.alpha.dtype == np.uint8
    assert texture.mask.dtype == np.uint8
    assert np.count_nonzero(texture.mask) > shape[0] * shape[1] * 0.15
    assert 0.25 < float((texture.alpha > 40).mean()) < 0.75
    assert np.count_nonzero(texture.alpha == 0) > shape[0] * shape[1] * 0.2
    assert int(texture.image[texture.mask > 0].mean()) > 150


def test_moustache_and_goatee_are_different_reference_materials():
    moustache = canonical_facial_hair_texture("moustache")
    goatee = canonical_facial_hair_texture("goatee")

    assert moustache.image.shape != goatee.image.shape
    assert not np.array_equal(moustache.image, goatee.image)
    assert not np.array_equal(moustache.alpha, goatee.alpha)


def test_reference_texture_is_cached_for_live_camera_frames():
    first = canonical_facial_hair_texture("goatee")
    second = canonical_facial_hair_texture("goatee")

    assert first is second


def test_invalid_facial_hair_texture_kind_is_rejected():
    with pytest.raises(ValueError, match="Unknown facial hair"):
        canonical_facial_hair_texture("full_beard")
