"""Cutting a card from its image: rotate, crop, then the corner mask (docs/RECIPE.md §5.2)

Every function takes and returns 8-bit RGBA as an (h, w, 4) uint8 array. Nothing is resampled.

The corner mask's antialiasing is part of the deck's bytes, so it is defined exactly, in
IEEE binary64, and computed one numpy ufunc per operation in the formula's order. Separate ufunc
calls can't be contracted into a fused multiply-add, and every operation used is exact or
correctly rounded, so every platform gets the same bytes. A distance is the square root of a sum
of squares, not libm's two-argument distance function, which isn't promised to round correctly.
"""

from __future__ import annotations

from typing import Final

import numpy as np
import numpy.typing as npt

from lxx.decks.cards import Box, Transforms
from lxx.decks.pixels import RGBA

# Rows computed at once by the mask, which bounds its float64 temporaries
_BAND: Final = 256


class TransformError(Exception):
    """An entry's transforms don't fit its image. The message names the entry, not a file."""


def rotate(rgba: RGBA, degrees: int) -> RGBA:
    """Rotate clockwise by 90, 180 or 270 degrees"""
    if degrees not in (90, 180, 270):
        raise ValueError("rotate takes 90, 180 or 270")
    return np.ascontiguousarray(np.rot90(rgba, k=-(degrees // 90)))


def crop(rgba: RGBA, box: Box) -> RGBA:
    """Keep the pixels inside `box`, which must lie inside the image"""
    x0, y0, x1, y1 = box
    height, width = rgba.shape[0], rgba.shape[1]
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("the crop runs past the image")
    return np.ascontiguousarray(rgba[y0:y1, x0:x1])


def mask(rgba: RGBA, bounds: Box, radius: float, origin: tuple[int, int] = (0, 0)) -> RGBA:
    """Round the corners: a rounded rectangle with corners of `radius`, bounded by `bounds`

    `bounds` and `origin` are in the rotated source image's coordinates, and `origin` is where
    `rgba`'s top-left pixel sits in them, the crop's `(x0, y0)`. `bounds` may run past `rgba`.
    Outside the rectangle alpha becomes 0, inside it is kept, and along its edge it is scaled
    by the pixel's coverage.
    """
    if not radius > 0:
        raise ValueError("radius must be > 0")
    height, width = rgba.shape[0], rgba.shape[1]
    out = rgba.copy()
    # Step 1's x coordinates are the same for every row
    qx = _q(origin[0], width, bounds[0], bounds[2], radius)[np.newaxis, :]
    for top in range(0, height, _BAND):
        rows = min(_BAND, height - top)
        qy = _q(origin[1] + top, rows, bounds[1], bounds[3], radius)[:, np.newaxis]
        levels = _levels(qx, qy, radius)
        alpha = out[top : top + rows, :, 3].astype(np.uint32)
        out[top : top + rows, :, 3] = (alpha * levels + 127) // 255
    return out


def _q(start: int, count: int, low: int, high: int, radius: float) -> npt.NDArray[np.float64]:
    """Steps 1 and 2 along one axis: q = |p - c| - (h - r)"""
    p = np.add(np.add(float(start), np.arange(count, dtype=np.float64)), 0.5)
    centre = (float(low) + float(high)) / 2.0
    half = (float(high) - float(low)) / 2.0
    return np.subtract(np.abs(np.subtract(p, centre)), half - radius)


def _levels(
    qx: npt.NDArray[np.float64], qy: npt.NDArray[np.float64], radius: float
) -> npt.NDArray[np.uint32]:
    """Steps 2 to 4: the signed distance, the coverage, then the 8-bit level"""
    ox = np.maximum(qx, 0.0)
    oy = np.maximum(qy, 0.0)
    outside = np.sqrt(np.add(np.multiply(ox, ox), np.multiply(oy, oy)))
    inside = np.minimum(np.maximum(qx, qy), 0.0)
    d = np.subtract(np.subtract(radius, outside), inside)
    k = np.minimum(np.maximum(np.add(0.5, d), 0.0), 1.0)
    return np.floor(np.add(np.multiply(255.0, k), 0.5)).astype(np.uint32)


def apply(rgba: RGBA, card: Transforms, label: str) -> RGBA:
    """An entry's transforms, with its defaults already applied, in order

    `label` names the entry, such as `card major_arcana.00`, in errors, in place of the file.
    """
    out = rgba if card.rotate is None else rotate(rgba, card.rotate)
    size = (out.shape[1], out.shape[0])
    problems = card.problems(size)
    if problems:
        key, message = problems[0]
        raise TransformError(f"{label}: {key}: {message}")
    if card.crop is not None:
        out = crop(out, card.crop)
    if card.corner_radius is not None:
        bounds = card.bounds(size) or (0, 0, *size)
        origin = (card.crop[0], card.crop[1]) if card.crop is not None else (0, 0)
        out = mask(out, bounds, card.corner_radius, origin)
    return out
