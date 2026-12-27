"""Finding a card's rounded outline from its corners in an image"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, NamedTuple

import numpy as np
import numpy.typing as npt

from lxx.images.decode import RGBA

type Floats = npt.NDArray[np.float64]

type Points = Floats
"""An (n, 2) array: each point's distance from a corner's vertical and horizontal frame edges"""

type Edges[T] = tuple[T, T, T, T]
"""A value for each edge of the frame, in a Box's order: left, top, right, bottom"""

type Corners[T] = tuple[T, T, T, T]
"""A value for each corner, in the order of CORNERS"""

EDGES: Final[Edges[str]] = ("left", "top", "right", "bottom")


class Corner(NamedTuple):
    name: str
    x_edge: int
    """The index in EDGES of its vertical edge"""
    y_edge: int
    """The index in EDGES of its horizontal edge"""


CORNERS: Final[Corners[Corner]] = (
    Corner("top left", 0, 1),
    Corner("top right", 2, 1),
    Corner("bottom left", 0, 3),
    Corner("bottom right", 2, 3),
)

MIN_WINDOW: Final = 8
"""The smallest window, in pixels, that has room for a fill and a card"""

MIN_EDGE_POINTS: Final = 4
"""The fewest points, over an edge's two corners, that place it"""

MIN_RADIUS_POINTS: Final = 10
"""The fewest points in a corner that count toward a radius"""

_WINDOW_SHARE: Final = 0.06
_FILL_SIZE: Final = 3
_MIN_CONTRAST: Final = 60.0
_HALF: Final = 0.5
_STEP: Final = 0.25
_RAYS: Final = 61
_NORMAL_REACH: Final = 3.0
_RESAMPLES: Final = 2
_SKEW_WEIGHT: Final = 0.05
"""How strongly the fit holds the skew at 0, which matters only where there are few points"""


class Outline(NamedTuple):
    """A rounded rectangle, placed by how far each side lies inside the frame's edge

    A scan can skew a card, so its corners may be shifted against each other.
    """

    insets: Edges[float]
    """At each side's middle. Negative where a side lies past the frame"""
    radius: float
    lean: float = 0.0
    """How much farther right the bottom corners lie than the top ones"""
    drop: float = 0.0
    """How much farther down the right corners lie than the left ones"""

    def corner_insets(self, corner: Corner) -> tuple[float, float]:
        """How far inside the frame's vertical and horizontal edges a corner's sides lie"""
        by_skew = _skew_slope(corner)
        return (
            self.insets[corner.x_edge] + by_skew * self.lean,
            self.insets[corner.y_edge] + by_skew * self.drop,
        )

    @property
    def upright_insets(self) -> Edges[float]:
        """The largest upright rectangle whose corners all lie inside the skewed ones"""
        left, top, right, bottom = self.insets
        across, down = abs(self.lean) / 2, abs(self.drop) / 2
        return (left + across, top + down, right + across, bottom + down)


@dataclass(frozen=True, slots=True)
class CornerPoints:
    """The points on the boundary between the fill and the card in each corner"""

    points: Corners[Points]
    rays: Corners[Points]
    """The first pass's points, which a corner has even where the fit missed it"""
    radius: float
    """The radius that fits this image's points best, which few points barely fix"""
    window_too_small: bool

    @property
    def shows_radius(self) -> bool:
        """Whether enough corners have enough points to trust the radius"""
        return sum(len(p) >= MIN_RADIUS_POINTS for p in self.points) >= 2


@dataclass(frozen=True, slots=True)
class PlacedOutline:
    outline: Outline
    residuals: Corners[float | None]
    """Rms distance in pixels from each corner's points to the outline, if it has a boundary"""
    edge_points: Edges[int]
    """The points that place each edge. 0 for an edge whose corners are both cut off."""


def default_window(width: int, height: int) -> int:
    """The side of the square searched in each corner of a frame"""
    return max(MIN_WINDOW, round(_WINDOW_SHARE * min(width, height)))


def find_corner_points(frame: RGBA, window: int | None = None) -> CornerPoints:
    """Find where the fill meets the card in each corner of a frame"""
    height, width = frame.shape[0], frame.shape[1]
    side = default_window(width, height) if window is None else window
    side = min(side, width // 2, height // 2)

    levels = _per_corner([_card_levels(_corner_window(frame, c, side)) for c in CORNERS])
    rays = _per_corner([_empty() if g is None else _cross_rays(g) for g in levels])
    points = rays
    outline = fit_outline(points, Outline((0.0, 0.0, 0.0, 0.0), side / 2))

    # Rays graze the ends of the arc, which biases the radius. Its normals don't.
    for _ in range(_RESAMPLES):
        points = _per_corner(
            [
                _empty() if g is None or not len(p) else _cross_normals(g, corner, outline)
                for g, corner, p in zip(levels, CORNERS, points, strict=True)
            ]
        )
        outline = fit_outline(points, outline)

    return CornerPoints(
        points=points,
        rays=rays,
        radius=outline.radius,
        window_too_small=any(len(p) and p.max() > side - 2 * _NORMAL_REACH for p in points),
    )


def place_outline(found: CornerPoints, radius: float) -> PlacedOutline | None:
    """Fit an outline of a known radius, or None unless two corners or more show it

    An edge whose corners are both cut off can't be seen, so it's put far enough past the frame
    to leave those corners square. A corner that shows a boundary but has no points in the fit
    is measured by its rays, so that a missed corner doesn't pass for one that's cut off.
    """
    points, unseen = _without_unseen_edges(found.points)
    if sum(len(p) > 0 for p in points) < 2:
        return None

    past = -float(math.ceil(radius))
    start = _per_edge([past if edge in unseen else 0.0 for edge in range(4)])
    outline = fit_outline(points, Outline(start, radius), fixed_radius=True)

    return PlacedOutline(
        outline=outline,
        residuals=_per_corner(
            [
                _rms(p if len(p) else rays, corner, outline)
                for p, rays, corner in zip(points, found.rays, CORNERS, strict=True)
            ]
        ),
        edge_points=_edge_points(points),
    )


def _rms(points: Points, corner: Corner, outline: Outline) -> float | None:
    if len(points) < MIN_EDGE_POINTS:
        return None
    return float(np.sqrt(np.mean(_distance_inside(points, corner, outline) ** 2)))


# ---------------------------------------------------------------------------
# Boundary points
# ---------------------------------------------------------------------------


def _corner_window(frame: RGBA, corner: Corner, side: int) -> Floats:
    """A corner's RGB window, flipped so that the frame's corner is at its top left"""
    flipped = frame[:, ::-1] if corner.x_edge == 2 else frame
    flipped = flipped[::-1] if corner.y_edge == 3 else flipped
    return flipped[:side, :side, :3].astype(np.float64)


def _card_levels(window: Floats) -> Floats | None:
    """Each pixel from the fill's color (0) to the card's (1), or None without a dark fill"""
    if len(window) < MIN_WINDOW:
        return None

    fill = np.median(window[:_FILL_SIZE, :_FILL_SIZE].reshape(-1, 3), axis=0)
    from_fill = window - fill
    distance = np.sqrt((from_fill**2).sum(axis=2))
    contrast = float(np.percentile(distance, 90))
    if contrast < _MIN_CONTRAST:
        return None

    card = np.median(from_fill[distance > contrast / 2], axis=0)
    # Where the frame cuts a corner off, a light border can pass for the fill of darker art
    if card.sum() <= 0:
        return None

    return (from_fill @ card) / (card @ card)


def _sample(levels: Floats, x: Floats, y: Floats) -> Floats:
    """Bilinear samples at points in pixel edges"""
    last = len(levels) - 1.001
    u, v = np.clip(x - 0.5, 0, last), np.clip(y - 0.5, 0, last)
    i, j = u.astype(np.intp), v.astype(np.intp)
    fu, fv = u - i, v - j
    upper = levels[j, i] * (1 - fu) + levels[j, i + 1] * fu
    lower = levels[j + 1, i] * (1 - fu) + levels[j + 1, i + 1] * fu
    return upper * (1 - fv) + lower * fv


def _cross_rays(levels: Floats) -> Points:
    """Where rays from the frame's corner first reach the card"""
    along = np.arange(1.0, len(levels) - 1, _STEP)
    angles = np.linspace(0, np.pi / 2, _RAYS + 2)[1:-1]
    out = []

    for ux, uy in zip(np.cos(angles), np.sin(angles), strict=True):
        above = _sample(levels, along * ux, along * uy) - _HALF
        reached = np.flatnonzero(above >= 0)
        if not len(reached) or reached[0] == 0:
            continue

        at = _crossing(along, above, int(reached[0]))
        out.append((at * ux, at * uy))

    return np.array(out, dtype=np.float64).reshape(-1, 2)


def _cross_normals(levels: Floats, corner: Corner, outline: Outline) -> Points:
    """Where the fitted arc's normals cross from the fill to the card, one per pixel of arc"""
    radius = outline.radius
    x_inset, y_inset = outline.corner_insets(corner)
    center_x, center_y = x_inset + radius, y_inset + radius
    inward = np.arange(-_NORMAL_REACH, _NORMAL_REACH + _STEP / 2, _STEP)
    count = math.ceil(np.pi / 2 * radius)
    angles = (np.arange(count) + 0.5) / count * np.pi / 2
    out = []

    for ux, uy in zip(np.cos(angles), np.sin(angles), strict=True):
        x, y = center_x - ux * (radius - inward), center_y - uy * (radius - inward)
        if min(x.min(), y.min()) < 0.5 or max(x.max(), y.max()) > len(levels) - 1:
            continue

        above = _sample(levels, x, y) - _HALF
        crossings = np.flatnonzero((above[:-1] < 0) != (above[1:] < 0))
        if len(crossings) != 1 or above[0] >= 0:
            continue

        at = radius - _crossing(inward, above, int(crossings[0]) + 1)
        out.append((center_x - ux * at, center_y - uy * at))

    return np.array(out, dtype=np.float64).reshape(-1, 2)


def _crossing(along: Floats, above: Floats, k: int) -> float:
    """Where a sampled line passes zero between samples k - 1 and k"""
    return float(along[k - 1] - _STEP * above[k - 1] / (above[k] - above[k - 1]))


# ---------------------------------------------------------------------------
# The fit
# ---------------------------------------------------------------------------


def fit_outline(
    points: Corners[Points], start: Outline, *, fixed_radius: bool = False
) -> Outline:
    """Least squares on the points' signed distance to the outline, by Levenberg-Marquardt

    An edge that no point depends on stays where it starts.
    """
    free = 6 if fixed_radius else 7
    values = np.array([*start.insets, start.lean, start.drop, start.radius], dtype=np.float64)
    errors, jacobian = _errors(points, values)
    damping = 1e-3

    for _ in range(100):
        slope = jacobian[:, :free]
        step = np.zeros(7)
        step[:free] = np.linalg.solve(
            slope.T @ slope + damping * np.eye(free), -slope.T @ errors
        )
        tried = values + step

        if tried[6] <= 1:
            damping *= 10
            continue

        new_errors, new_jacobian = _errors(points, tried)
        if new_errors @ new_errors <= errors @ errors:
            values, errors, jacobian = tried, new_errors, new_jacobian
            damping = max(damping / 10, 1e-9)
        else:
            damping *= 10

        if np.abs(step).max() < 1e-6:
            break

    return _outline(values)


def _outline(values: Floats) -> Outline:
    lean, drop, radius = (float(v) for v in values[4:])
    return Outline(_per_edge([float(v) for v in values[:4]]), radius, lean, drop)


def _skew_slope(corner: Corner) -> float:
    """How a corner's x inset changes with lean, and its y inset with drop"""
    right, bottom = corner.x_edge == 2, corner.y_edge == 3
    return 0.5 if right != bottom else -0.5


def _errors(points: Corners[Points], values: Floats) -> tuple[Floats, Floats]:
    """Every point's signed distance and the held skew, and their slopes by each value"""
    outline = _outline(values)
    errors, slopes = [], []

    for p, corner in zip(points, CORNERS, strict=True):
        errors.append(_distance_inside(p, corner, outline))
        toward = _outward(_beyond_centers(p, corner, outline))
        by_skew = _skew_slope(corner)
        slope = np.zeros((len(p), 7))
        slope[:, corner.x_edge] = -toward[:, 0]
        slope[:, corner.y_edge] = -toward[:, 1]
        slope[:, 4] = -toward[:, 0] * by_skew
        slope[:, 5] = -toward[:, 1] * by_skew
        slope[:, 6] = 1 - toward.sum(axis=1)
        slopes.append(slope)

    held = np.zeros((2, 7))
    held[0, 4] = held[1, 5] = _SKEW_WEIGHT
    errors.append(held @ values)
    slopes.append(held)

    return np.concatenate(errors), np.concatenate(slopes)


def _beyond_centers(points: Points, corner: Corner, outline: Outline) -> Floats:
    """How far each point lies past the center of the corner's arc, toward each edge"""
    insets = np.array(outline.corner_insets(corner))
    return insets + outline.radius - points


def _distance_inside(points: Points, corner: Corner, outline: Outline) -> Floats:
    """The corner mask's own signed distance (lxx.images.transforms), positive inside"""
    beyond = _beyond_centers(points, corner, outline)
    outside = np.sqrt((np.maximum(beyond, 0.0) ** 2).sum(axis=1))
    return outline.radius - outside - np.minimum(beyond.max(axis=1), 0.0)


def _outward(beyond: Floats) -> Floats:
    """The unit vector from each point to its nearest place on the outline"""
    past = np.maximum(beyond, 0.0)
    length = np.sqrt((past**2).sum(axis=1, keepdims=True))
    straight = np.eye(2)[beyond.argmax(axis=1)]
    return np.where(length > 0, past / np.where(length > 0, length, 1.0), straight)


# ---------------------------------------------------------------------------
# Edges
# ---------------------------------------------------------------------------


def _edge_points(points: Corners[Points]) -> Edges[int]:
    counts = [0, 0, 0, 0]
    for p, corner in zip(points, CORNERS, strict=True):
        counts[corner.x_edge] += len(p)
        counts[corner.y_edge] += len(p)
    return _per_edge(counts)


def _without_unseen_edges(points: Corners[Points]) -> tuple[Corners[Points], frozenset[int]]:
    """Drop the points of every corner on an edge that too few points place

    Dropping a corner takes points from its other edge, so this repeats until nothing changes.
    """
    unseen: frozenset[int] = frozenset()

    while True:
        counts = _edge_points(points)
        found = frozenset(edge for edge in range(4) if counts[edge] < MIN_EDGE_POINTS)
        if found <= unseen:
            return points, unseen

        # A dropped corner's points are gone, so what was unseen stays unseen
        unseen = found
        points = _per_corner(
            [
                _empty() if {corner.x_edge, corner.y_edge} & unseen else p
                for p, corner in zip(points, CORNERS, strict=True)
            ]
        )


def _empty() -> Points:
    return np.empty((0, 2), dtype=np.float64)


def _per_corner[T](values: list[T]) -> Corners[T]:
    a, b, c, d = values
    return (a, b, c, d)


def _per_edge[T](values: list[T]) -> Edges[T]:
    a, b, c, d = values
    return (a, b, c, d)
