"""Scaling + encoding images"""

from __future__ import annotations

import io
from typing import Final

import numpy as np
from PIL import Image

from lxx.images.decode import RGBA

FILTER: Final = "lanczos"
WIDTH_RULE: Final = "round-half-up"


class UpscaleError(ValueError):
    """A height taller than the image"""


def scaled_width(width: int, height: int, target: int) -> int:
    """width x target / height rounded half up"""
    if width < 1 or height < 1 or target < 1:
        raise ValueError("sizes are positive")

    return max(1, (2 * width * target + height) // (2 * height))


def scale(rgba: RGBA, target: int) -> RGBA:
    """The image at target pixels tall."""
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


def encode_png(rgba: RGBA, level: int) -> bytes:
    """An 8-bit RGBA PNG with no ancillary chunks"""
    out = io.BytesIO()

    Image.fromarray(rgba, "RGBA").save(out, "PNG", compress_level=level, optimize=False)

    return out.getvalue()


def encode_webp(rgba: RGBA, *, lossless: bool, quality: int, method: int) -> bytes:
    """A still WebP with no metadata. Lossless keeps every pixel, transparent ones included"""
    out = io.BytesIO()

    Image.fromarray(rgba, "RGBA").save(
        out,
        "WEBP",
        lossless=lossless,
        quality=quality,
        method=method,
        exact=lossless,
        alpha_quality=100,
    )

    return out.getvalue()
