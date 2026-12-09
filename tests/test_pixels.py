"""lxx-pixels/1, on drawn images"""

from __future__ import annotations

import hashlib
import io
import struct

import numpy as np
import pytest
from images import drawn, encode, image, opaque, png, png16_rgb
from PIL import Image, ImageCms, PngImagePlugin

from lxx.images.bindings import pixel_hash
from lxx.images.decode import DecodeError, decode, is_image


def test_the_definition_is_pinned() -> None:
    # Changing this hash means a new binding, never a new value for lxx-pixels/1
    rgba = np.array(
        [[[255, 0, 0, 255], [0, 255, 0, 128]], [[0, 0, 255, 0], [12, 34, 56, 78]]],
        dtype=np.uint8,
    )
    expected = "89c6325ed7cb694192f6667b90e5254895e80cbd7caaf01a2a9269d9854b6943"
    by_hand = hashlib.sha256(b"lxx-pixels/1\n2x2 RGBA8\n" + rgba.tobytes()).hexdigest()
    assert pixel_hash(rgba) == by_hand
    assert pixel_hash(decode(png(rgba))) == expected


def test_shape_is_hashed() -> None:
    flat = np.zeros((1, 4, 4), dtype=np.uint8)
    assert pixel_hash(flat) != pixel_hash(flat.reshape(2, 2, 4))
    assert pixel_hash(flat) != pixel_hash(flat.reshape(4, 1, 4))


def _srgb() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _oriented(orientation: int = 6) -> Image.Exif:
    exif = Image.Exif()
    exif[0x0112] = orientation
    return exif


def _metadata() -> PngImagePlugin.PngInfo:
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", "<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")
    info.add(b"gAMA", struct.pack(">I", 45455))
    info.add(b"cHRM", struct.pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000))
    return info


@pytest.mark.parametrize(
    ("fmt", "options"),
    [
        ("PNG", {"compress_level": 0}),
        ("PNG", {"compress_level": 9}),
        ("WEBP", {"lossless": True, "exact": True}),
        ("PNG", {"icc_profile": _srgb()}),
        ("WEBP", {"lossless": True, "exact": True, "icc_profile": _srgb()}),
        ("PNG", {"exif": _oriented()}),
        ("WEBP", {"lossless": True, "exact": True, "exif": _oriented()}),
        *[("TIFF", {"exif": _oriented(o)}) for o in range(1, 9)],
        ("PNG", {"dpi": (300, 300), "pnginfo": _metadata()}),
    ],
)
def test_encodings_and_metadata_dont_change_the_hash(
    fmt: str, options: dict[str, object]
) -> None:
    rgba = drawn(7, 5)
    assert pixel_hash(decode(encode(image(rgba), fmt, **options))) == pixel_hash(rgba)


def test_zlib_levels_really_give_different_files() -> None:
    rgba = drawn(64, 64)
    assert png(rgba, compress_level=0) != png(rgba, compress_level=9)


def test_no_alpha_is_opaque() -> None:
    rgba = opaque()
    rgb = Image.fromarray(np.ascontiguousarray(rgba[..., :3]), "RGB")
    assert pixel_hash(decode(encode(rgb, "PNG"))) == pixel_hash(rgba)


def test_grayscale_and_palette_take_transparency_from_trns() -> None:
    gray = Image.new("L", (2, 1))
    gray.putpixel((1, 0), 9)
    assert decode(encode(gray, "PNG", transparency=0)).tolist() == [
        [[0, 0, 0, 0], [9, 9, 9, 255]]
    ]
    palette = Image.new("P", (2, 1))
    palette.putpalette([255, 0, 0, 0, 255, 0])
    palette.putpixel((1, 0), 1)
    assert decode(encode(palette, "PNG", transparency=0)).tolist() == [
        [[255, 0, 0, 0], [0, 255, 0, 255]]
    ]


def test_a_changed_pixel_changes_the_hash() -> None:
    rgba = drawn()
    changed = rgba.copy()
    changed[2, 3, 1] ^= 1
    assert pixel_hash(decode(png(changed))) != pixel_hash(rgba)


def test_lossy_jpeg_changes_the_hash() -> None:
    rgba = opaque(16, 16)
    rgb = Image.fromarray(np.ascontiguousarray(rgba[..., :3]), "RGB")
    jpeg = decode(encode(rgb, "JPEG", quality=90))
    assert jpeg.shape == rgba.shape
    assert pixel_hash(jpeg) != pixel_hash(rgba)


def test_sixteen_bit_rgb_png_fails() -> None:
    data = png16_rgb(3, 2)
    # Pillow alone wouldn't notice: it reads this as plain 8-bit RGB
    assert Image.open(io.BytesIO(data)).mode == "RGB"
    with pytest.raises(DecodeError, match="16-bit"):
        decode(data)


def test_sixteen_bit_grayscale_png_fails() -> None:
    wide = Image.fromarray(np.arange(12, dtype=np.uint16).reshape(3, 4) * 5000)
    with pytest.raises(DecodeError, match="16-bit"):
        decode(encode(wide, "PNG"))


def test_sixteen_bit_tiff_fails() -> None:
    wide = Image.fromarray(np.arange(12, dtype=np.uint16).reshape(3, 4) * 5000)
    with pytest.raises(DecodeError, match="16-bit"):
        decode(encode(wide, "TIFF"))


@pytest.mark.parametrize("fmt", ["PNG", "WEBP", "TIFF"])
def test_multi_frame_fails(fmt: str) -> None:
    first, second = image(drawn(seed=1)), image(drawn(seed=2))
    data = encode(first, fmt, save_all=True, append_images=[second])
    with pytest.raises(DecodeError, match="multi-frame"):
        decode(data)


def test_not_an_image_fails_without_saying_much() -> None:
    with pytest.raises(DecodeError, match="unidentified image"):
        decode(b"just some text")


def test_a_truncated_image_fails() -> None:
    data = png(drawn(32, 32))
    with pytest.raises(DecodeError):
        decode(data[: len(data) // 2])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.png", True),
        ("a.PNG", True),
        ("a.Jpeg", True),
        ("a.jpg", True),
        ("a.webp", True),
        ("a.tif", True),
        ("a.TIFF", True),
        ("a.gif", False),
        ("a.zip", False),
        ("png", False),
    ],
)
def test_is_image(name: str, expected: bool) -> None:
    assert is_image(name) is expected


def test_jpeg_orientation_is_not_applied() -> None:
    rgb = Image.fromarray(np.ascontiguousarray(opaque(16, 8)[..., :3]), "RGB")
    plain = decode(encode(rgb, "JPEG", quality=90))
    oriented = decode(encode(rgb, "JPEG", quality=90, exif=_oriented(6)))
    assert oriented.shape == (8, 16, 4)
    assert pixel_hash(oriented) == pixel_hash(plain)
