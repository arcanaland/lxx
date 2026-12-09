"""Images drawn for the tests, in memory or under tmp_path. No real image is ever read."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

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
