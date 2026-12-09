"""Scaling an entry to a deck height and encoding it as PNG

These settings fix a built deck's bytes, so changing any of them changes every deck's sha256.
"""

from __future__ import annotations

import io
from typing import Final

import numpy as np
from PIL import Image

from lxx.images.decode import RGBA

FILTER: Final = "lanczos"
WIDTH_RULE: Final = "round-half-up"
COMPRESS_LEVEL: Final = 9


class UpscaleError(ValueError):
    """A height taller than the image"""


def scaled_width(width: int, height: int, target: int) -> int:
    """`width · target / height` rounded half up, in integers only, and at least 1"""
    if width < 1 or height < 1 or target < 1:
        raise ValueError("sizes are positive")
    return max(1, (2 * width * target + height) // (2 * height))


def scale(rgba: RGBA, target: int) -> RGBA:
    """The image at `target` pixels tall, keeping its aspect ratio. Never upscales."""
    height, width = rgba.shape[0], rgba.shape[1]
    if target > height:
        raise UpscaleError(f"h{target} is taller than the image's {height}px")
    if target == height:
        return rgba

    # Pillow premultiplies RGBA by its alpha before resampling and divides it out after
    picture = Image.fromarray(rgba, "RGBA")
    size = (scaled_width(width, height, target), target)
    resized = picture.resize(size, Image.Resampling.LANCZOS)
    return np.ascontiguousarray(np.asarray(resized, dtype=np.uint8))


def encode_png(rgba: RGBA) -> bytes:
    """An 8-bit RGBA PNG with no ancillary chunks: IHDR, IDAT and IEND only"""
    out = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(
        out, "PNG", compress_level=COMPRESS_LEVEL, optimize=False
    )
    return out.getvalue()
