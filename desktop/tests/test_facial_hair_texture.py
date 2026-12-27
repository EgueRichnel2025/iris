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
    mask_pixels = texture.mask > 0
    visible_hair = (texture.alpha[mask_pixels] > 0).mean()
    assert np.count_nonzero(texture.mask) > shape[0] * shape[1] * 0.15
    assert int(texture.image[mask_pixels].mean()) > 180
    # Hair strokes occupy only part of the patch; there is no opaque white base.
    assert 0.15 < visible_hair < 0.55
    assert texture.strands.ndim == 3
    assert texture.strands.shape[1:] == (3, 2)
    assert texture.strand_colors.shape == (len(texture.strands), 3)
    assert texture.strand_alpha.shape == (len(texture.strands),)
    assert np.count_nonzero(texture.alpha[~mask_pixels]) == 0
    assert float(np.median(texture.alpha[mask_pixels])) <= 10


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
