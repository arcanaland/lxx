"""The lxx-pixels/1 binding: decoded 8-bit RGBA pixels and their hash (docs/RECIPE.md §8.3)

An image is decoded by Pillow and converted to RGBA, and nothing else: no EXIF orientation, ICC
profile, gamma or chromaticity is applied, so re-encoding or stripping metadata keeps the hash.
16-bit and multi-frame images are refused rather than silently reduced.

Errors here never name a file. The caller knows which card it was looking for and says that.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Final

import numpy as np
import numpy.typing as npt
from PIL import Image, TiffImagePlugin, UnidentifiedImageError

TAG: Final = "lxx-pixels/1"

# File extensions that are images, compared case-insensitively. Anything else isn't one.
EXTENSIONS: Final = frozenset({".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"})

# Pillow formats tried when opening, so a file never decodes as something unexpected
_FORMATS: Final = ("PNG", "JPEG", "WEBP", "TIFF")

# Modes that hold 8 bits per channel and convert to RGBA without reducing precision
_EIGHT_BIT_MODES: Final = frozenset({"1", "L", "LA", "P", "PA", "RGB", "RGBA", "CMYK", "YCbCr"})

_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_TIFF_BITS_PER_SAMPLE: Final = 258
_TIFF_ORIENTATION: Final = 274

# The inverse of each transpose Pillow's exif_transpose makes for an orientation
_UNDO_ORIENTATION: Final = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}

type RGBA = npt.NDArray[np.uint8]
"""An image as an (h, w, 4) C-contiguous uint8 array"""


class PixelError(Exception):
    """An image that lxx-pixels/1 can't decode. The message names no file."""


def is_image(name: str | Path) -> bool:
    return Path(name).suffix.lower() in EXTENSIONS


def decode(source: Path | bytes) -> RGBA:
    """Decode an image file, or its bytes, to 8-bit RGBA"""
    data = source if isinstance(source, bytes) else source.read_bytes()
    _refuse_wide_png(data)
    try:
        with Image.open(io.BytesIO(data), formats=_FORMATS) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise PixelError("multi-frame images aren't supported")
            orientation = 1
            if isinstance(image, TiffImagePlugin.TiffImageFile):
                _refuse_wide_tiff(image)
                orientation = image.tag_v2.get(_TIFF_ORIENTATION, 1)
            image.load()
            if image.mode not in _EIGHT_BIT_MODES:
                raise PixelError(f"images in Pillow mode {image.mode} aren't 8-bit")
            converted = image.convert("RGBA")
            # Pillow applies a TIFF's orientation as it loads it, so undo that
            undo = _UNDO_ORIENTATION.get(orientation) if isinstance(orientation, int) else None
            if undo is not None:
                converted = converted.transpose(undo)
    except UnidentifiedImageError:
        raise PixelError("not a PNG, JPEG, WebP or TIFF image") from None
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        # Pillow's message may quote the file's own bytes, but never its name
        raise PixelError(f"can't decode: {type(exc).__name__}") from None
    array = np.asarray(converted, dtype=np.uint8)
    return np.ascontiguousarray(array)


def pixel_hash(rgba: RGBA) -> str:
    """The lxx-pixels/1 hash: sha256 over the tag, the size and the raw RGBA bytes"""
    if rgba.dtype != np.uint8 or rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("expected an (h, w, 4) uint8 array")
    height, width = rgba.shape[0], rgba.shape[1]
    digest = hashlib.sha256()
    digest.update(f"{TAG}\n".encode())
    digest.update(f"{width}x{height} RGBA8\n".encode())
    digest.update(np.ascontiguousarray(rgba).tobytes())
    return digest.hexdigest()


def _refuse_wide_png(data: bytes) -> None:
    # Pillow reads a 16-bit RGB(A) PNG as 8-bit RGB(A) and says nothing, so its mode can't tell.
    # IHDR is always the first chunk: signature, length, b"IHDR", width, height, bit depth.
    if not data.startswith(_PNG_SIGNATURE) or data[12:16] != b"IHDR" or len(data) < 25:
        return
    depth = data[24]
    if depth > 8:
        raise PixelError(f"{depth}-bit images aren't supported")


def _refuse_wide_tiff(image: TiffImagePlugin.TiffImageFile) -> None:
    bits = image.tag_v2.get(_TIFF_BITS_PER_SAMPLE, 8)
    widest = max(bits) if isinstance(bits, tuple) else bits
    if not isinstance(widest, int) or widest > 8:
        raise PixelError(f"{widest}-bit images aren't supported")
