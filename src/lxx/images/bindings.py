"""Bindings: how an image set's images are identified (docs/RECIPE.md §8.3)"""

from __future__ import annotations

import hashlib
from typing import Final

import numpy as np

from lxx.images.decode import RGBA

PIXELS: Final = "lxx-pixels/1"


def pixel_hash(rgba: RGBA) -> str:
    """The lxx-pixels/1 hash: sha256 over the tag, the size and the raw RGBA bytes"""
    if rgba.dtype != np.uint8 or rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("expected an (h, w, 4) uint8 array")
    height, width = rgba.shape[0], rgba.shape[1]
    digest = hashlib.sha256()
    digest.update(f"{PIXELS}\n".encode())
    digest.update(f"{width}x{height} RGBA8\n".encode())
    digest.update(np.ascontiguousarray(rgba).tobytes())
    return digest.hexdigest()
