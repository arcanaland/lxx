"""Scaling to a deck height and encoding PNG, on drawn images"""

from __future__ import annotations

import hashlib
import io
import struct

import numpy as np
import pytest
from images import drawn, opaque
from PIL import Image

from lxx.images.decode import RGBA
from lxx.images.scale import UpscaleError, encode_png, encode_webp, scale, scaled_width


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


@pytest.mark.parametrize("rgba", [drawn(5, 4), opaque(5, 4)], ids=["alpha", "opaque"])
def test_png_is_rgba8_with_no_ancillary_chunks(rgba: RGBA) -> None:
    chunks = _chunks(encode_png(rgba, 6))
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    header = chunks[0][1]
    assert (header[8], header[9]) == (8, 6)  # bit depth 8, color type RGBA


def test_png_round_trips() -> None:
    rgba = drawn(5, 4)
    with Image.open(io.BytesIO(encode_png(rgba, 6))) as decoded:
        assert np.array_equal(np.asarray(decoded.convert("RGBA")), rgba)


def test_scaled_png_bytes_are_pinned() -> None:
    # A change here changes every built deck's sha256: the filter, the width rule, the PNG
    # settings, or the Pillow or zlib that Pillow bundles
    rgba = drawn(70, 121, seed=5)
    rgba[:10, :10, 3] = 0
    data = encode_png(scale(rgba, 60), 9)
    assert hashlib.sha256(data).hexdigest() == (
        "8bcdddc1e332d34ba49f0ce1fea2213906fd9797e47cbe71a40cac4616643462"
    )


def _pinned_input() -> RGBA:
    rgba = drawn(70, 121, seed=5)
    rgba[:10, :10, 3] = 0
    return scale(rgba, 60)


def test_png_level_is_the_recipes_choice() -> None:
    rgba = _pinned_input()
    fast, slow = encode_png(rgba, 1), encode_png(rgba, 9)
    assert fast != slow

    for data in (fast, slow):
        with Image.open(io.BytesIO(data)) as decoded:
            assert np.array_equal(np.asarray(decoded.convert("RGBA")), rgba)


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
    ("lossless", "chunks", "sha256"),
    [
        (
            False,
            [b"VP8X", b"ALPH", b"VP8 "],
            "eeada6b216497a23b699e6294d6b9cb66d6aad9bce82701a469f9c227c6ab7ae",
        ),
        (
            True,
            [b"VP8L"],
            "eab542de6f91fa6b55ddf9c9c79da76b9d47dafa056f9b33796e701e31541223",
        ),
    ],
    ids=["lossy", "lossless"],
)
def test_scaled_webp_bytes_are_pinned(lossless: bool, chunks: list[bytes], sha256: str) -> None:
    # A change here changes every WebP deck's sha256: the settings, or the libwebp that
    # Pillow bundles. No metadata chunk is ever written.
    data = encode_webp(_pinned_input(), lossless=lossless, quality=90, method=4)
    assert _webp_chunks(data) == chunks
    assert hashlib.sha256(data).hexdigest() == sha256


def test_lossless_webp_round_trips() -> None:
    rgba = drawn(5, 4)
    data = encode_webp(rgba, lossless=True, quality=90, method=4)
    with Image.open(io.BytesIO(data)) as decoded:
        decoded_rgba = np.asarray(decoded.convert("RGBA"))
    # exact=False lets the encoder change the color of fully transparent pixels
    visible = rgba[..., 3] > 0
    assert np.array_equal(decoded_rgba[visible], rgba[visible])
    assert np.array_equal(decoded_rgba[..., 3], rgba[..., 3])
