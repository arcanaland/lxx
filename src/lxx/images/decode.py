"""Decoding image files"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Final

import numpy as np
import numpy.typing as npt
from PIL import Image, TiffImagePlugin, UnidentifiedImageError

EXTENSIONS: Final = frozenset({".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"})

_FORMATS: Final = ("PNG", "JPEG", "WEBP", "TIFF")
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


class DecodeError(Exception):
    """An image that can't be decoded."""


def is_image(name: str | Path) -> bool:
    return Path(name).suffix.lower() in EXTENSIONS


def decode(source: Path | bytes) -> RGBA:
    """Decode an image file (or its bytes) to 8-bit RGBA"""
    data = source if isinstance(source, bytes) else source.read_bytes()
    _refuse_wide_png(data)

    try:
        with Image.open(io.BytesIO(data), formats=_FORMATS) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise DecodeError("multi-frame images aren't supported")

            orientation = 1
            if isinstance(image, TiffImagePlugin.TiffImageFile):
                _refuse_wide_tiff(image)
                orientation = image.tag_v2.get(_TIFF_ORIENTATION, 1)

            image.load()
            if image.mode not in _EIGHT_BIT_MODES:
                raise DecodeError(f"images in Pillow mode {image.mode} aren't 8-bit")

            converted = image.convert("RGBA")
            # Pillow applies a TIFF's orientation as it loads it, so undo that
            undo = _UNDO_ORIENTATION.get(orientation) if isinstance(orientation, int) else None
            if undo is not None:
                converted = converted.transpose(undo)

    except UnidentifiedImageError:
        raise DecodeError("unidentified image") from None

    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        # avoid quoting filename
        raise DecodeError(f"can't decode: {type(exc).__name__}") from None

    array = np.asarray(converted, dtype=np.uint8)
    return np.ascontiguousarray(array)


def _refuse_wide_png(data: bytes) -> None:
    # Pillow reads a 16-bit RGB(A) PNG as 8-bit without saying so: check IHDR's bit depth
    if not data.startswith(_PNG_SIGNATURE) or data[12:16] != b"IHDR" or len(data) < 25:
        return

    depth = data[24]
    if depth > 8:
        raise DecodeError(f"{depth}-bit images aren't supported")


def _refuse_wide_tiff(image: TiffImagePlugin.TiffImageFile) -> None:
    bits = image.tag_v2.get(_TIFF_BITS_PER_SAMPLE, 8)
    widest = max(bits) if isinstance(bits, tuple) else bits
    if not isinstance(widest, int) or widest > 8:
        raise DecodeError(f"{widest}-bit images aren't supported")
