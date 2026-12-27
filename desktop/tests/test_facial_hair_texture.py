import numpy as np
import pytest

from iris.vision.facial_hair_texture import canonical_facial_hair_texture


@pytest.mark.parametrize(
    ("kind", "shape"),
    (
        ("moustache", (160, 384)),
        ("goatee", (320, 256)),
    ),
)
def test_facial_hair_texture_has_a_cached_white_hair_patch(kind, shape):
    texture = canonical_facial_hair_texture(kind)

    assert texture.image.shape == (*shape, 3)
    assert texture.alpha.shape == shape
    assert texture.mask.shape == shape
    assert texture.image.dtype == np.uint8
    assert texture.alpha.dtype == np.uint8
    assert np.count_nonzero(texture.mask) > shape[0] * shape[1] * 0.15
    assert int(texture.image[texture.mask > 0].mean()) > 180
    assert np.count_nonzero(texture.alpha) > np.count_nonzero(texture.mask) * 0.7


def test_moustache_and_goatee_use_distinct_shapes_and_hair_patterns():
    moustache = canonical_facial_hair_texture("moustache")
    goatee = canonical_facial_hair_texture("goatee")

    assert moustache.image.shape != goatee.image.shape
    assert not np.array_equal(moustache.alpha[: min(moustache.alpha.shape[0], goatee.alpha.shape[0]),
                                             : min(moustache.alpha.shape[1], goatee.alpha.shape[1])],
                              goatee.alpha[: min(moustache.alpha.shape[0], goatee.alpha.shape[0]),
                                           : min(moustache.alpha.shape[1], goatee.alpha.shape[1])])


def test_facial_hair_texture_is_reproducible_and_cached():
    first = canonical_facial_hair_texture("goatee", seed=123)
    second = canonical_facial_hair_texture("goatee", seed=123)
    other = canonical_facial_hair_texture("goatee", seed=124)

    assert first is second
    assert not np.array_equal(first.image, other.image)


def test_invalid_texture_style_is_rejected():
    with pytest.raises(ValueError, match="Unknown facial hair"):
        canonical_facial_hair_texture("full_beard")

    with pytest.raises(ValueError, match="BGR"):
        canonical_facial_hair_texture("moustache", color=(256, 240, 242))
