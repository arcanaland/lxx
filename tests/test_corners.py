"""Finding a drawn card's rounded outline from its corners"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import pytest
from images import FILL, draw_card, soften

from lxx.images.corners import (
    CORNERS,
    MIN_RADIUS_POINTS,
    CornerPoints,
    PlacedOutline,
    find_corner_points,
    place_outline,
)
from lxx.images.decode import RGBA

WIDTH, HEIGHT, RADIUS = 1500, 2700, 50.0

type Insets = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Scan:
    insets: Insets
    found: CornerPoints = field(repr=False)


def _scan(insets: Insets, blur: float, noise: float, seed: int) -> Scan:
    card = draw_card(WIDTH, HEIGHT, insets, RADIUS, art_inset=100)
    return Scan(insets, find_corner_points(soften(card, blur, noise, seed)))


def _scans(blur: float, noise: float, count: int = 8) -> list[Scan]:
    """Cards the frame cut differently, most of them well below the bottom corners' middle"""
    rng = np.random.default_rng(1)
    return [
        _scan(
            (
                rng.uniform(-6, 3),
                rng.uniform(-6, 3),
                rng.uniform(-6, 3),
                rng.uniform(-30, -10),
            ),
            blur,
            noise,
            seed,
        )
        for seed in range(count)
    ]


def _deck_radius(scans: list[Scan]) -> float:
    assert all(scan.found.shows_radius for scan in scans)
    return round(float(np.median([scan.found.radius for scan in scans])) * 2) / 2


def _placed(found: CornerPoints, radius: float = RADIUS) -> PlacedOutline:
    placed = place_outline(found, radius)
    assert placed is not None
    return placed


@pytest.mark.parametrize(
    ("blur", "noise", "slack", "min_points"),
    [
        pytest.param(1, 3, 0.0, 4, id="clean"),
        pytest.param(2, 6, 0.5, MIN_RADIUS_POINTS, id="soft"),
    ],
)
def test_the_decks_radius_and_every_edge_are_found(
    blur: float, noise: float, slack: float, min_points: int
) -> None:
    scans = _scans(blur, noise)
    radius = _deck_radius(scans)
    assert abs(radius - RADIUS) <= slack

    checked = 0
    for scan in scans:
        placed = _placed(scan.found, radius)
        for edge in range(4):
            if placed.edge_points[edge] >= min_points:
                assert placed.outline.insets[edge] == pytest.approx(scan.insets[edge], abs=0.5)
                checked += 1
        assert not scan.found.window_too_small
        # A sliver of fill below an edge that too few points place is left in, and flagged
        for corner, rms in zip(CORNERS, placed.residuals, strict=True):
            seen = placed.edge_points[corner.x_edge] and placed.edge_points[corner.y_edge]
            assert rms is None or (rms < 1 if seen else rms > 1)
    assert checked >= 3 * len(scans)


def _skewed(insets: Insets, lean: int, drop: int) -> RGBA:
    """A card whose quarters are shifted, as its corners are where a scan skews it"""
    card = np.empty((HEIGHT, WIDTH, 4), dtype=np.uint8)
    left, top, right, bottom = insets
    for low in (False, True):
        for far in (False, True):
            x = lean / 2 if low else -lean / 2
            y = drop / 2 if far else -drop / 2
            shifted = (left + x, top + y, right - x, bottom - y)
            rows = slice(HEIGHT // 2, None) if low else slice(0, HEIGHT // 2)
            columns = slice(WIDTH // 2, None) if far else slice(0, WIDTH // 2)
            card[rows, columns] = draw_card(WIDTH, HEIGHT, shifted, RADIUS)[rows, columns]
    return card


@pytest.mark.parametrize(("lean", "drop"), [(6, 0), (-4, 6), (0, -6)])
def test_a_skewed_cards_corners_are_all_found(lean: int, drop: int) -> None:
    insets = (-6.0, -4.0, -5.0, -8.0)
    found = find_corner_points(soften(_skewed(insets, lean, drop), 1, 3))
    # One card fixes its radius loosely, so the deck takes the median
    assert found.radius == pytest.approx(RADIUS, abs=2)
    placed = _placed(found)
    assert placed.outline.insets == pytest.approx(insets, abs=0.5)
    assert (placed.outline.lean, placed.outline.drop) == pytest.approx((lean, drop), abs=0.5)
    assert all(rms is not None and rms < 0.5 for rms in placed.residuals)
    across, down = abs(lean) / 2, abs(drop) / 2
    assert placed.outline.upright_insets == pytest.approx(
        (insets[0] + across, insets[1] + down, insets[2] + across, insets[3] + down), abs=0.5
    )


def test_a_corner_the_fit_missed_has_a_residual() -> None:
    card = draw_card(WIDTH, HEIGHT, (-4.0, 2.0, -3.0, -1.0), RADIUS)
    found = find_corner_points(card)
    missed = replace(found, points=(*found.points[:3], np.empty((0, 2))))
    off = replace(missed, rays=(*found.rays[:3], found.rays[3] + 5))
    assert _placed(missed).residuals[3] == pytest.approx(0, abs=0.5)
    rms = _placed(off).residuals[3]
    assert rms is not None and rms > 1


def _cut_off(card: RGBA, *corners: tuple[int, int]) -> RGBA:
    """Paint a corner light, as if the frame had cut it square"""
    out = card.copy()
    for row, column in corners:
        out[
            slice(-90, None) if row else slice(0, 90),
            slice(-90, None) if column else slice(0, 90),
            :3,
        ] = 240
    return out


def test_three_corners_place_every_edge() -> None:
    insets = (-4.0, 2.0, -3.0, -1.0)
    card = _cut_off(draw_card(WIDTH, HEIGHT, insets, RADIUS), (1, 1))
    placed = _placed(find_corner_points(soften(card, 1, 3)))
    assert placed.residuals[3] is None
    assert placed.outline.insets == pytest.approx(insets, abs=0.5)


def test_an_edge_with_both_corners_cut_off_goes_past_the_frame() -> None:
    insets = (-4.0, 2.0, -3.0, -1.0)
    card = _cut_off(draw_card(WIDTH, HEIGHT, insets, RADIUS), (1, 0), (1, 1))
    found = find_corner_points(soften(card, 1, 3))
    placed = _placed(found, 50.5)
    assert placed.outline.insets[3] == -math.ceil(50.5)
    assert placed.edge_points[3] == 0
    assert _placed(found).outline.insets[:3] == pytest.approx(insets[:3], abs=0.5)


@pytest.mark.parametrize("art_inset", [20, 40, 60])
def test_a_light_border_isnt_the_fill_where_a_corner_is_cut_off(art_inset: int) -> None:
    insets = (-3.0, 2.0, -2.0, -60.0)
    card = draw_card(WIDTH, HEIGHT, insets, RADIUS, art_inset=art_inset)
    placed = _placed(find_corner_points(soften(card, 1, 3)))
    assert placed.residuals[2:] == (None, None)
    assert placed.outline.insets == pytest.approx((*insets[:3], -RADIUS), abs=0.5)


def test_one_corner_places_nothing() -> None:
    card = _cut_off(
        draw_card(WIDTH, HEIGHT, (0.0, 0.0, 0.0, 0.0), RADIUS), (0, 1), (1, 0), (1, 1)
    )
    found = find_corner_points(card)
    assert len(found.points[0]) >= MIN_RADIUS_POINTS
    assert not found.shows_radius
    assert place_outline(found, RADIUS) is None


@pytest.mark.parametrize("size", [(300, 500), (9, 9), (1, 1)])
def test_a_flat_image_has_no_boundary(size: tuple[int, int]) -> None:
    dark = np.full((size[1], size[0], 4), FILL, dtype=np.uint8)
    found = find_corner_points(dark)
    assert not found.shows_radius
    assert not any(len(points) for points in found.points)
    assert place_outline(found, RADIUS) is None


def test_a_window_the_arc_runs_past_is_too_small() -> None:
    card = draw_card(400, 600, (1.0, 1.0, 1.0, 1.0), 40)
    assert find_corner_points(card, 30).window_too_small
    assert not find_corner_points(card, 60).window_too_small
