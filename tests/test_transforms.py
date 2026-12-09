"""rotate, crop and the corner mask, on drawn images"""

from __future__ import annotations

import math

import numpy as np
import pytest
from images import drawn, opaque, png
from PIL import Image, ImageDraw

from lxx.decks.cards import Box, ExactCard
from lxx.decks.pixels import RGBA, decode, pixel_hash
from lxx.decks.transforms import TransformError, apply, crop, mask, rotate

RED = [255, 0, 0, 255]
PIXELS = "a" * 64


def marked(width: int = 3, height: int = 2) -> RGBA:
    """A black image with one red pixel at its top-left"""
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., 3] = 255
    rgba[0, 0] = RED
    return rgba


def red_at(rgba: RGBA) -> tuple[int, int]:
    ((y, x),) = np.argwhere((rgba == RED).all(axis=-1))
    return int(x), int(y)


def card(**transforms: object) -> ExactCard:
    return ExactCard.model_validate({"ref": "major_arcana.00", "pixels": PIXELS, **transforms})


def reference(rgba: RGBA, bounds: Box, radius: float, origin: tuple[int, int]) -> RGBA:
    """The mask's five steps, one pixel at a time in Python floats"""
    out = rgba.copy()
    cx, cy = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
    hx, hy = (bounds[2] - bounds[0]) / 2, (bounds[3] - bounds[1]) / 2
    for j in range(rgba.shape[0]):
        for i in range(rgba.shape[1]):
            px, py = origin[0] + i + 0.5, origin[1] + j + 0.5
            qx, qy = abs(px - cx) - (hx - radius), abs(py - cy) - (hy - radius)
            ox, oy = max(qx, 0.0), max(qy, 0.0)
            d = radius - math.sqrt(ox * ox + oy * oy) - min(max(qx, qy), 0.0)
            k = min(max(0.5 + d, 0.0), 1.0)
            m = math.floor(255 * k + 0.5)
            out[j, i, 3] = (int(rgba[j, i, 3]) * m + 127) // 255
    return out


# --- rotate and crop ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("degrees", "shape", "where"),
    [(90, (3, 2), (1, 0)), (180, (2, 3), (2, 1)), (270, (3, 2), (0, 2))],
)
def test_rotate_is_clockwise(
    degrees: int, shape: tuple[int, int], where: tuple[int, int]
) -> None:
    out = rotate(marked(), degrees)
    assert out.shape[:2] == shape
    assert red_at(out) == where
    assert out.flags.c_contiguous


def test_rotate_is_lossless() -> None:
    rgba = drawn(7, 5)
    assert np.array_equal(rotate(rotate(rgba, 90), 270), rgba)
    assert np.array_equal(rotate(rotate(rgba, 180), 180), rgba)


def test_crop() -> None:
    rgba = marked(6, 5)
    rgba[0, 0] = [0, 0, 0, 255]
    rgba[3, 4] = RED
    out = crop(rgba, (2, 1, 6, 5))
    assert out.shape[:2] == (4, 4)
    assert red_at(out) == (2, 2)


@pytest.mark.parametrize("box", [(0, 0, 7, 2), (0, 0, 3, 3), (-1, 0, 3, 2), (2, 0, 2, 2)])
def test_crop_stays_inside(box: Box) -> None:
    with pytest.raises(ValueError, match="past the image"):
        crop(marked(), box)


def test_rotate_then_crop() -> None:
    # The crop is in the rotated image's coordinates
    out = apply(marked(3, 2), card(rotate=90, crop=[1, 0, 2, 1]), "card major_arcana.00")
    assert out.tolist() == [[RED]]


# --- the mask ----------------------------------------------------------------------


def test_a_mask_past_the_frame_keeps_the_card_and_drops_the_field() -> None:
    # A rounded card on a dark field, shifted down until its bottom edge is cut off
    picture = Image.new("RGBA", (40, 60), (10, 10, 10, 255))
    ImageDraw.Draw(picture).rounded_rectangle((5, 10, 34, 69), radius=6, fill="white")
    rgba = decode(png(np.asarray(picture)))
    out = apply(rgba, card(corner_radius=6, mask=[5, 10, 35, 70]), "card major_arcana.00")

    alpha = out[..., 3]
    assert alpha[:10].max() == 0  # the field above the card
    assert alpha[:, :5].max() == 0 and alpha[:, 35:].max() == 0  # and beside it
    assert alpha[10, 5] == 0  # outside the rounded corner
    assert (alpha[16:, 5:35] == 255).all()  # the card, down to the frame's edge
    assert (alpha[59, 5:35] == 255).all()  # its bottom corners are past the frame
    assert 0 < alpha[12, 6] < 255  # the antialiased edge
    assert np.array_equal(out[..., :3], rgba[..., :3])


def test_a_mask_equal_to_the_bounds_is_the_same_as_none() -> None:
    rgba = opaque(30, 40)
    assert np.array_equal(
        apply(rgba, card(corner_radius=5), "card major_arcana.00"),
        apply(rgba, card(corner_radius=5, mask=[0, 0, 30, 40]), "card major_arcana.00"),
    )
    cropped = card(crop=[3, 4, 27, 36], corner_radius=5)
    masked = card(crop=[3, 4, 27, 36], corner_radius=5, mask=[3, 4, 27, 36])
    assert np.array_equal(
        apply(rgba, cropped, "card major_arcana.00"),
        apply(rgba, masked, "card major_arcana.00"),
    )


def test_a_source_without_alpha_is_masked() -> None:
    rgb = Image.fromarray(np.ascontiguousarray(opaque(20, 20)[..., :3]), "RGB")
    out = apply(decode(png(np.asarray(rgb.convert("RGBA")))), card(corner_radius=4), "x")
    assert out[0, 0, 3] == 0 and out[10, 10, 3] == 255
    assert 0 < out[0, 2, 3] < 255


def test_partial_alpha_is_scaled_not_replaced() -> None:
    rgba = opaque(20, 20)
    rgba[..., 3] = 100
    out = mask(rgba, (0, 0, 20, 20), 4.0)
    assert out[10, 10, 3] == 100
    assert out[0, 0, 3] == 0
    expected = reference(rgba, (0, 0, 20, 20), 4.0, (0, 0))
    assert np.array_equal(out, expected)
    assert 0 < out[0, 2, 3] < 100


@pytest.mark.parametrize(
    ("size", "bounds", "radius", "origin"),
    [
        ((64, 48), (-5, 0, 60, 50), 7.5, (2, 3)),
        ((31, 17), (0, 0, 31, 17), 8.5, (0, 0)),
        ((25, 25), (3, 3, 22, 22), 0.25, (0, 0)),
        ((12, 600), (-3, -40, 10, 610), 5.0, (1, 1)),  # taller than one band
        ((40, 30), (0, 0, 40, 30), 1 / 3, (0, 0)),
    ],
)
def test_the_mask_is_the_five_steps(
    size: tuple[int, int], bounds: Box, radius: float, origin: tuple[int, int]
) -> None:
    rgba = drawn(*size)
    assert np.array_equal(
        mask(rgba, bounds, radius, origin), reference(rgba, bounds, radius, origin)
    )


def test_the_mask_is_pinned() -> None:
    # Changing this hash means a new method or binding version, never a new value
    ys, xs = np.mgrid[0:48, 0:64]
    rgba = np.stack([xs * 4, ys * 5, (xs + ys) % 256, np.full_like(xs, 255)], axis=-1)
    rgba = np.ascontiguousarray(rgba.astype(np.uint8))
    transforms = card(crop=[2, 3, 62, 45], mask=[-5, 0, 60, 50], corner_radius=7.5)
    out = apply(rgba, transforms, "card major_arcana.00")
    assert out.shape == (42, 60, 4)
    assert np.array_equal(out, reference(rgba[3:45, 2:62], (-5, 0, 60, 50), 7.5, (2, 3)))
    assert pixel_hash(out) == "1ef1cb4dce1d78ae14a796814a418d530f054ac392e1e7b541cc397bd3299bb1"


# --- what needs the image ----------------------------------------------------------


@pytest.mark.parametrize(
    ("transforms", "key"),
    [
        ({"crop": [0, 0, 10, 11]}, "crop"),
        ({"rotate": 90, "crop": [0, 0, 20, 10]}, "crop"),
        ({"corner_radius": 2, "mask": [20, 0, 30, 10]}, "mask"),
        ({"corner_radius": 6}, "corner_radius"),
    ],
)
def test_transforms_that_dont_fit_the_image(transforms: dict[str, object], key: str) -> None:
    with pytest.raises(TransformError) as exc:
        apply(opaque(20, 10), card(**transforms), "back classic")
    assert str(exc.value).startswith(f"back classic: {key}: ")
