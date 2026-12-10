"""How a deck's images are encoded"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BeforeValidator, Discriminator, Field, Tag

from lxx.recipes.toml import Strict, fail, tag


class PngEncoding(Strict):
    """8-bit RGBA PNG at a zlib level"""

    format: Literal["png"]
    level: Annotated[int, Field(ge=0, le=9)] = 6


class WebpEncoding(Strict):
    """WebP, lossy or lossless"""

    format: Literal["webp"]
    lossless: bool = False
    quality: Annotated[int, Field(ge=0, le=100)] = 90
    method: Annotated[int, Field(ge=0, le=6)] = 4


def _encoding(value: object) -> str | None:
    match value:
        case {"format": "png"} | PngEncoding():
            return tag("png")
        case {"format": "webp"} | WebpEncoding():
            return tag("webp")
        case _:
            return None


def _known_format(value: object) -> object:
    match value:
        case {"format": "png" | "webp"}:
            pass
        case {"format": _}:
            raise fail("must be png or webp", ("format",))
        case dict():
            raise fail("required: png or webp", ("format",))
    return value


Encoding = Annotated[
    Annotated[
        Annotated[PngEncoding, Tag(tag("png"))] | Annotated[WebpEncoding, Tag(tag("webp"))],
        Discriminator(_encoding),
    ],
    BeforeValidator(_known_format),
]
