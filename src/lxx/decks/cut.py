"""Cutting an entry from its image: its transforms, in order (docs/RECIPE.md §5.2)"""

from __future__ import annotations

from lxx.images.decode import RGBA
from lxx.images.geometry import Box, overlap, shorter_side
from lxx.images.transforms import crop, mask, rotate
from lxx.recipes.cards import Entry


class TransformError(Exception):
    """An entry's transforms don't fit its image. The message names the entry, not a file."""


def problems(entry: Entry, size: tuple[int, int]) -> list[tuple[str, str]]:
    """The rules that need the rotated image's `(width, height)`, as `(key, message)` pairs"""
    whole: Box = (0, 0, *size)
    out = []
    if entry.crop is not None and (entry.crop[2] > size[0] or entry.crop[3] > size[1]):
        out.append(("crop", "the crop runs past the rotated image"))
    if entry.mask is not None and entry.crop is None and not overlap(entry.mask, whole):
        out.append(("mask", "the mask doesn't overlap the image"))
    radius, bounds = entry.corner_radius, entry.bounds
    if radius is not None and bounds is None and radius > shorter_side(whole) / 2:
        message = "corner_radius is more than half the image's shorter side"
        out.append(("corner_radius", message))
    return out


def apply(rgba: RGBA, entry: Entry) -> RGBA:
    """An entry's transforms, with its defaults already applied: rotate, crop, then the mask"""
    out = rgba if entry.rotate is None else rotate(rgba, entry.rotate)
    size = (out.shape[1], out.shape[0])
    if found := problems(entry, size):
        key, message = found[0]
        raise TransformError(f"{entry.label}: {key}: {message}")
    if entry.crop is not None:
        out = crop(out, entry.crop)
    if entry.corner_radius is not None:
        bounds = entry.bounds or (0, 0, *size)
        top_left = (entry.crop[0], entry.crop[1]) if entry.crop is not None else (0, 0)
        out = mask(out, bounds, entry.corner_radius, top_left)
    return out
