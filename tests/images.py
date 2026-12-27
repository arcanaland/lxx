"""Images drawn for the tests, in memory or under tmp_path. No real image is ever read."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path

import numpy as np
import numpy.typing as npt
from PIL import Image, ImageFilter

from lxx.images.decode import RGBA


def drawn(width: int = 5, height: int = 4, seed: int = 0) -> RGBA:
    """An RGBA image with every channel varying, partial alpha included"""
    ys, xs = np.mgrid[0:height, 0:width]
    rgba = np.stack(
        [
            (xs * 37 + seed) % 256,
            (ys * 53 + seed * 3) % 256,
            (xs * ys * 11 + seed * 7) % 256,
            255 - (xs + ys) * 9 % 256,
        ],
        axis=-1,
    )
    return np.ascontiguousarray(rgba.astype(np.uint8))


def opaque(width: int = 5, height: int = 4, seed: int = 0) -> RGBA:
    rgba = drawn(width, height, seed)
    rgba[..., 3] = 255
    return rgba


def image(rgba: RGBA) -> Image.Image:
    return Image.fromarray(rgba, "RGBA")


def encode(picture: Image.Image, fmt: str, **options: object) -> bytes:
    out = io.BytesIO()
    picture.save(out, fmt, **options)
    return out.getvalue()


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def png(rgba: RGBA, **options: object) -> bytes:
    return encode(image(rgba), "PNG", **options)


def _chunk(kind: bytes, body: bytes) -> bytes:
    return (
        struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    )


def png16_rgb(width: int, height: int) -> bytes:
    """A 16-bit-per-channel RGB PNG, which Pillow can read but not write"""
    header = struct.pack(">IIBBBBB", width, height, 16, 2, 0, 0, 0)
    row = b"\x00" + b"".join(struct.pack(">HHH", x * 4000, 30000, 65535) for x in range(width))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(row * height))
        + _chunk(b"IEND", b"")
    )


FILL = 25
"""The gray of the field around a drawn card"""


def inside_card(
    width: int, height: int, insets: tuple[float, float, float, float], radius: float
) -> npt.NDArray[np.float64]:
    """Each pixel center's distance inside a rounded card, given by its insets from the frame"""
    left, top, right, bottom = insets
    x, y = np.arange(width) + 0.5, np.arange(height) + 0.5
    beyond_x = np.maximum(left - x, x - (width - right))[np.newaxis, :] + radius
    beyond_y = np.maximum(top - y, y - (height - bottom))[:, np.newaxis] + radius
    outside = np.sqrt(np.maximum(beyond_x, 0) ** 2 + np.maximum(beyond_y, 0) ** 2)
    return radius - outside - np.minimum(np.maximum(beyond_x, beyond_y), 0)


def draw_card(
    width: int,
    height: int,
    insets: tuple[float, float, float, float],
    radius: float,
    *,
    art_inset: int = 0,
) -> RGBA:
    """A light card with rounded corners on a dark field, with a darker middle for its art"""
    coverage = np.clip(inside_card(width, height, insets, radius) + 0.5, 0, 1)
    gray = FILL + coverage * (240 - FILL)
    if art_inset:
        gray[art_inset:-art_inset, art_inset:-art_inset] = 120
    rgba = np.full((height, width, 4), 255, dtype=np.uint8)
    rgba[..., :3] = np.rint(gray)[..., np.newaxis]
    return rgba


def soften(rgba: RGBA, blur: float, noise: float, seed: int = 0) -> RGBA:
    """Blur an image, then add noise, as a scanner does"""
    blurred = image(rgba).convert("RGB").filter(ImageFilter.GaussianBlur(blur))
    rng = np.random.default_rng(seed)
    noisy = np.asarray(blurred, dtype=np.float64) + rng.normal(0, noise, (*rgba.shape[:2], 1))
    out = rgba.copy()
    out[..., :3] = np.clip(np.rint(noisy), 0, 255)
    return out
