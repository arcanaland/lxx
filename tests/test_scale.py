"""Scaling to a deck height and encoding PNG and WebP, on drawn images"""

from __future__ import annotations

import io
import struct

import numpy as np
import pytest
from images import drawn, opaque
from PIL import Image

from lxx.decks.cut import apply
from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA
from lxx.images.scale import UpscaleError, encode_png, encode_webp, scale, scaled_width
from lxx.recipes.cards import ExactCard


@pytest.mark.parametrize(
    ("width", "height", "target", "expected"),
    [
        (1500, 2700, 1200, 667),  # 666.67
        (1500, 2700, 2700, 1500),
        (3, 2, 1, 2),  # 1.5 rounds up
        (5, 2, 1, 3),  # 2.5 rounds up
        (7, 4, 2, 4),  # 3.5 rounds up
        (1, 1000, 1, 1),  # 0.001, at least 1
        (1000, 3, 2, 667),  # 666.67
    ],
)
def test_scaled_width_rounds_half_up(
    width: int, height: int, target: int, expected: int
) -> None:
    assert scaled_width(width, height, target) == expected


@pytest.mark.parametrize("sizes", [(0, 1, 1), (1, 0, 1), (1, 1, 0)])
def test_scaled_width_takes_positive_sizes(sizes: tuple[int, int, int]) -> None:
    with pytest.raises(ValueError, match="positive"):
        scaled_width(*sizes)


def test_scale_refuses_to_upscale() -> None:
    with pytest.raises(UpscaleError, match="h5 is taller"):
        scale(drawn(5, 4), 5)


def test_scale_to_the_same_height_leaves_the_pixels() -> None:
    rgba = drawn(5, 4)
    assert scale(rgba, 4) is rgba


def test_scale_keeps_the_aspect_ratio() -> None:
    assert scale(drawn(70, 121), 60).shape == (60, 35, 4)


def test_transparent_color_doesnt_bleed() -> None:
    # Transparent red beside opaque blue: premultiplied resampling gives the red no weight
    rgba = np.zeros((40, 40, 4), dtype=np.uint8)
    rgba[:, :20] = (255, 0, 0, 0)
    rgba[:, 20:] = (0, 0, 255, 255)
    scaled = scale(rgba, 9)
    visible = scaled[scaled[..., 3] > 0]
    assert visible.size and int(visible[:, 0].max()) == 0


def _chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    out: list[tuple[bytes, bytes]] = []
    at = 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        out.append((data[at + 4 : at + 8], data[at + 8 : at + 8 + length]))
        at += 12 + length
    return out


# --- the encoders -------------------------------------------------------------
# Their bytes differ by CPU, so they're tested for what they write, never pinned


def _with_hidden_color() -> RGBA:
    # Fully transparent pixels that still carry a color, which an encoder may drop
    rgba = drawn(70, 121, seed=5)
    rgba[:10, :10, 3] = 0
    assert rgba[:10, :10, :3].any()
    return rgba


def _decoded(data: bytes) -> RGBA:
    with Image.open(io.BytesIO(data)) as decoded:
        return np.ascontiguousarray(np.asarray(decoded.convert("RGBA")))


@pytest.mark.parametrize("level", [0, 6, 9])
@pytest.mark.parametrize("rgba", [drawn(5, 4), opaque(5, 4)], ids=["alpha", "opaque"])
def test_png_is_rgba8_with_no_ancillary_chunks(rgba: RGBA, level: int) -> None:
    chunks = _chunks(encode_png(rgba, level))
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    header = chunks[0][1]
    assert (header[8], header[9]) == (8, 6)  # bit depth 8, color type RGBA


@pytest.mark.parametrize("level", [0, 6, 9])
def test_png_keeps_every_pixel(level: int) -> None:
    rgba = _with_hidden_color()
    assert pixel_hash(_decoded(encode_png(rgba, level))) == pixel_hash(rgba)


def test_png_level_is_the_recipes_choice() -> None:
    rgba = _with_hidden_color()
    assert encode_png(rgba, 1) != encode_png(rgba, 9)


def _webp_chunks(data: bytes) -> list[bytes]:
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    out: list[bytes] = []
    at = 12
    while at < len(data):
        (length,) = struct.unpack("<I", data[at + 4 : at + 8])
        out.append(data[at : at + 4])
        at += 8 + length + (length & 1)
    return out


@pytest.mark.parametrize(
    ("lossless", "chunks"),
    [(False, [b"VP8X", b"ALPH", b"VP8 "]), (True, [b"VP8L"])],
    ids=["lossy", "lossless"],
)
def test_webp_has_no_metadata(lossless: bool, chunks: list[bytes]) -> None:
    data = encode_webp(_with_hidden_color(), lossless=lossless, quality=90, method=4)
    assert _webp_chunks(data) == chunks


def test_lossless_webp_keeps_every_pixel() -> None:
    # Transparent pixels' color included, so a published deck can be checked by its pixels
    rgba = _with_hidden_color()
    data = encode_webp(rgba, lossless=True, quality=90, method=4)
    assert pixel_hash(_decoded(data)) == pixel_hash(rgba)


def test_lossy_webp_keeps_alpha() -> None:
    rgba = _with_hidden_color()
    data = encode_webp(rgba, lossless=False, quality=90, method=4)
    assert np.array_equal(_decoded(data)[..., 3], rgba[..., 3])


@pytest.mark.parametrize(
    ("lossless", "quality"),
    [(False, 50), (True, 90)],
    ids=["quality", "lossless"],
)
def test_webp_settings_are_the_recipes_choice(lossless: bool, quality: int) -> None:
    rgba = _with_hidden_color()
    default = encode_webp(rgba, lossless=False, quality=90, method=4)
    assert encode_webp(rgba, lossless=lossless, quality=quality, method=4) != default


# --- the pixels before encoding ----------------------------------------------------
# A deck's content is its pixels before encoding, so these pins hold on every CPU or the
# content promise doesn't. The encoders are tested above for properties, not bytes.


def _card(**transforms: object) -> ExactCard:
    return ExactCard.model_validate(
        {"ref": "major_arcana.00", "pixels": "a" * 64, **transforms}
    )


@pytest.mark.parametrize(
    ("size", "target", "expected"),
    [
        ((70, 121), 60, "7745f144bbead13d15b377170c3ff4dc55e43cbccd8738f65adc755306744071"),
        ((300, 540), 97, "898be72934e63c55c3152e18a8a2ff93c7a833ef92a6bbc538b0e4bcc071cf77"),
        ((257, 255), 254, "f1da1874e1c67a8b1d4b56e1355dcc127735d34e32acfb5d3fbccee98e1da634"),
        ((64, 640), 7, "0bb3fe37f1054082e6eb9554d52646497b761c01f94078691f65476a1ee3e982"),
    ],
)
def test_scaled_pixels_are_pinned(size: tuple[int, int], target: int, expected: str) -> None:
    # A change here changes every deck's content digest: the filter, the width rule, or
    # Pillow's resampler
    rgba = drawn(*size, seed=5)
    rgba[:10, :10, 3] = 0
    assert pixel_hash(scale(rgba, target)) == expected


def test_a_cut_and_scaled_card_is_pinned() -> None:
    # Every step before the encoder: rotate, crop, the corner mask past the frame, Lanczos
    rgba = drawn(260, 150, seed=11)
    entry = _card(rotate=90, crop=[6, 4, 146, 254], mask=[-4, -3, 144, 253], corner_radius=9.5)
    assert pixel_hash(scale(apply(rgba, entry), 120)) == (
        "8f7621a57fd44a0df64781440d1673fa41b9dd30da8c9db8295638f4d1c57e32"
    )
