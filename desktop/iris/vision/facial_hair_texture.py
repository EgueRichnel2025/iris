"""Reference-derived photographic textures for the moustache and goatee."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import cv2
import numpy as np
from numpy.typing import NDArray

from iris.vision.model_assets import facial_hair_texture_path


HairPatchKind = Literal["moustache", "goatee"]


@dataclass(frozen=True, slots=True)
class FacialHairTexture:
    """A cropped BGR hair texture with its reference-derived alpha mask."""

    image: NDArray[np.uint8]
    alpha: NDArray[np.uint8]
    mask: NDArray[np.uint8]


@lru_cache(maxsize=2)
def canonical_facial_hair_texture(kind: HairPatchKind) -> FacialHairTexture:
    """Load one transparent hair texture extracted from the visual reference.

    The actual hair fibres and their soft highlights are preserved from the
    reference photo. Geometry is applied separately by the live compositor,
    so these textures are never resized into a face-independent sticker.
    """
    if kind not in {"moustache", "goatee"}:
        raise ValueError(f"Unknown facial hair texture kind: {kind}")

    path = facial_hair_texture_path(kind)
    if not path.is_file():
        raise FileNotFoundError(
            f"Facial hair texture not found: {path}"
        )

    bgra = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if (
        bgra is None
        or bgra.ndim != 3
        or bgra.shape[2] != 4
        or bgra.dtype != np.uint8
    ):
        raise ValueError(
            f"Facial hair texture must be an RGBA PNG: {path}"
        )

    image = np.ascontiguousarray(bgra[:, :, :3])
    alpha = np.ascontiguousarray(bgra[:, :, 3])
    mask = np.where(alpha > 0, 255, 0).astype(np.uint8)
    if not np.any(mask):
        raise ValueError(f"Facial hair texture has an empty alpha mask: {path}")

    return FacialHairTexture(image=image, alpha=alpha, mask=mask)
