"""Rectangles in pixel edges"""

from __future__ import annotations

type Box = tuple[int, int, int, int]
"""`(x0, y0, x1, y1)` in pixel edges: pixel (i, j) spans [i, i+1] x [j, j+1]"""


def overlap(a: Box, b: Box) -> bool:
    """Whether two boxes share any area"""
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def shorter_side(box: Box) -> int:
    return min(box[2] - box[0], box[3] - box[1])
