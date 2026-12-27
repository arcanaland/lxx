"""Fitting a deck's corner radius and its entries' masks to their images"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lxx.decks.cut import apply
from lxx.decks.find import find_card, require_cards
from lxx.images.corners import (
    CORNERS,
    EDGES,
    MIN_RADIUS_POINTS,
    CornerPoints,
    Corners,
    Edges,
    PlacedOutline,
    find_corner_points,
    place_outline,
)
from lxx.images.geometry import Box
from lxx.inputs.index import PixelIndex
from lxx.recipes.cards import CardList, ExactEntry

MAX_RESIDUAL: Final = 1.0
"""The rms in pixels past which a corner's fit is flagged"""

_SQUARE_SHARE: Final = 0.25
"""An entry with an own radius under this share of the deck's has square corners"""


@dataclass(frozen=True, slots=True)
class FittedEntry:
    entry: ExactEntry
    mask: Box
    residuals: Corners[float | None]
    """Rms in pixels before the mask was squared up and rounded, None without a boundary"""
    warnings: tuple[str, ...]

    @property
    def flagged(self) -> bool:
        return any(rms is not None and rms > MAX_RESIDUAL for rms in self.residuals)


@dataclass(frozen=True, slots=True)
class UnfittedEntry:
    entry: ExactEntry
    reason: str
    median_mask: Box | None
    """The faces' median mask on this entry's own frame, if any face was fitted"""


@dataclass(frozen=True, slots=True)
class DeckCorners:
    radius: float | None
    """The deck's corner radius, or None if no entry shows one"""
    fitted: tuple[FittedEntry, ...]
    unfitted: tuple[UnfittedEntry, ...]
    median_insets: Edges[float] | None
    """How far inside the frame the faces' masks lie, at the median"""

    @property
    def complete(self) -> bool:
        """Whether every entry has a mask that isn't flagged"""
        return not self.unfitted and not any(found.flagged for found in self.fitted)


@dataclass(frozen=True, slots=True)
class _Measured:
    entry: ExactEntry
    frame: Box
    """What the entry keeps of its rotated image, in that image's coordinates"""
    corners: CornerPoints


def fit_deck_corners(
    cards: CardList,
    directory: Path,
    index: PixelIndex,
    *,
    window: int | None = None,
    jobs: int = 1,
) -> DeckCorners:
    """Fit one corner radius for the deck and a mask for each entry"""
    require_cards(cards, directory, index, jobs=jobs)
    # One image at a time: only its points are kept
    measured = [_measure(entry, directory, index, window) for entry in cards.entries()]

    radius = _deck_radius(measured)
    placed = [(m, None if radius is None else _place(m, radius)) for m in measured]
    faces = [
        p.outline.upright_insets for m, p in placed if p is not None and m.entry.kind == "card"
    ]
    median = _median_insets(faces)

    return DeckCorners(
        radius=radius,
        fitted=tuple(_fitted(m, p) for m, p in placed if p is not None),
        unfitted=tuple(
            UnfittedEntry(
                m.entry,
                _why_unfitted(m, radius),
                None if median is None else _mask(m.frame, median),
            )
            for m, p in placed
            if p is None
        ),
        median_insets=median,
    )


def _measure(
    entry: ExactEntry, directory: Path, index: PixelIndex, window: int | None
) -> _Measured:
    # Only the entry's rotation and crop make its frame. Its current mask has no say in the fit.
    uncut = entry.model_copy(update={"corner_radius": None, "mask": None})
    pixels = apply(find_card(entry, directory, index), uncut)
    frame = entry.crop or (0, 0, pixels.shape[1], pixels.shape[0])
    return _Measured(entry, frame, find_corner_points(pixels, window))


def _deck_radius(measured: list[_Measured]) -> float | None:
    """The median of the entries' own radii, to the nearest half pixel"""
    radii = [m.corners.radius for m in measured if m.corners.shows_radius]
    return round(statistics.median(radii) * 2) / 2 if radii else None


def _place(measured: _Measured, radius: float) -> PlacedOutline | None:
    if _is_square(measured, radius):
        return None
    return place_outline(measured.corners, radius)


def _is_square(measured: _Measured, radius: float) -> bool:
    """Whether what was found is a square shape, such as the art inside a dark border"""
    return measured.corners.radius < _SQUARE_SHARE * radius


def _fitted(measured: _Measured, placed: PlacedOutline) -> FittedEntry:
    warnings = [
        f"the {name} corner's residual is {rms:.2f} px, over {MAX_RESIDUAL:.1f}"
        for (name, *_), rms in zip(CORNERS, placed.residuals, strict=True)
        if rms is not None and rms > MAX_RESIDUAL
    ]
    warnings += [
        f"only {count} points place the {edge} edge"
        for edge, count in zip(EDGES, placed.edge_points, strict=True)
        if 0 < count < MIN_RADIUS_POINTS
    ]
    if measured.corners.window_too_small:
        warnings.append("a corner reaches the window's far edge, so try a larger --window")

    return FittedEntry(
        entry=measured.entry,
        mask=_mask(measured.frame, placed.outline.upright_insets),
        residuals=placed.residuals,
        warnings=tuple(warnings),
    )


def _why_unfitted(measured: _Measured, radius: float | None) -> str:
    corners = sum(len(points) > 0 for points in measured.corners.points)
    if corners == 0:
        return "no corner has a boundary between a dark fill and the card"
    if radius is None:
        return (
            f"no entry has {MIN_RADIUS_POINTS} boundary points in each of two corners, "
            "which the deck's radius needs"
        )
    if _is_square(measured, radius):
        return "the boundary in its corners is square"
    return "too few corners have a boundary to place its edges"


def _median_insets(insets: list[Edges[float]]) -> Edges[float] | None:
    if not insets:
        return None
    left, top, right, bottom = (
        statistics.median([entry[edge] for entry in insets]) for edge in range(4)
    )
    return (left, top, right, bottom)


def _mask(frame: Box, insets: Edges[float]) -> Box:
    """The mask on a frame, rounded inward so that it never keeps a line of fill"""
    left, top, right, bottom = (math.ceil(inset) for inset in insets)
    return (frame[0] + left, frame[1] + top, frame[2] - right, frame[3] - bottom)
