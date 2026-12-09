"""Rotation, crop and corner mask"""

from __future__ import annotations

from typing import Final

import numpy as np
import numpy.typing as npt

from lxx.images.decode import RGBA
from lxx.images.geometry import Box

# Rows the mask computes at once, which bounds the size of its float arrays
_ROWS_PER_BATCH: Final = 256


def rotate(rgba: RGBA, degrees: int) -> RGBA:
    """Rotate clockwise by 90, 180 or 270 degrees"""
    if degrees not in (90, 180, 270):
        raise ValueError("rotate takes 90, 180 or 270")

    return np.ascontiguousarray(np.rot90(rgba, k=-(degrees // 90)))


def crop(rgba: RGBA, box: Box) -> RGBA:
    x0, y0, x1, y1 = box
    height, width = rgba.shape[0], rgba.shape[1]

    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("the crop runs past the image")

    return np.ascontiguousarray(rgba[y0:y1, x0:x1])


def mask(rgba: RGBA, bounds: Box, radius: float, top_left: tuple[int, int] = (0, 0)) -> RGBA:
    """Round the corners"""
    if not radius > 0:
        raise ValueError("radius must be > 0")

    height, width = rgba.shape[0], rgba.shape[1]
    out = rgba.copy()

    x0, y0, x1, y1 = bounds
    columns_beyond = _beyond_inner_edges(top_left[0], width, x0, x1, radius)[np.newaxis, :]
    for first_row in range(0, height, _ROWS_PER_BATCH):
        rows = min(_ROWS_PER_BATCH, height - first_row)
        rows_beyond = _beyond_inner_edges(top_left[1] + first_row, rows, y0, y1, radius)
        opacity = _opacity(columns_beyond, rows_beyond[:, np.newaxis], radius)
        batch = out[first_row : first_row + rows, :, 3]

        # alpha × opacity / 255
        batch[:] = (batch.astype(np.uint32) * opacity + 127) // 255

    return out


def _beyond_inner_edges(
    first: int, count: int, low: int, high: int, radius: float
) -> npt.NDArray[np.float64]:
    """How far each pixel center along one axis lies past the inner rectangle's edges"""
    centres = np.add(np.add(float(first), np.arange(count, dtype=np.float64)), 0.5)
    middle = (float(low) + float(high)) / 2.0
    half_size = (float(high) - float(low)) / 2.0
    from_middle = np.abs(np.subtract(centres, middle))

    return np.subtract(from_middle, half_size - radius)


def _opacity(
    columns_beyond: npt.NDArray[np.float64], rows_beyond: npt.NDArray[np.float64], radius: float
) -> npt.NDArray[np.uint32]:
    """Each pixel's coverage by the rounded rectangle from 0 to 255"""
    past_x = np.maximum(columns_beyond, 0.0)
    past_y = np.maximum(rows_beyond, 0.0)

    distance_outside = np.sqrt(np.add(np.multiply(past_x, past_x), np.multiply(past_y, past_y)))

    depth_inside = np.minimum(np.maximum(columns_beyond, rows_beyond), 0.0)

    inside_edge = np.subtract(np.subtract(radius, distance_outside), depth_inside)

    coverage = np.minimum(np.maximum(np.add(0.5, inside_edge), 0.0), 1.0)
    return np.floor(np.add(np.multiply(255.0, coverage), 0.5)).astype(np.uint32)
