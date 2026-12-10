"""The [build] table in the recipe"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, ClassVar, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Discriminator,
    Field,
    Tag,
    model_validator,
)

from lxx.recipes.inputs import Name
from lxx.recipes.terms import Binding, Extractor, Method, Parser, terms, unknown
from lxx.recipes.toml import Count, Include, Key, Sha256, Strict, Text, fail, tag

HATCH: Final = "untrusted_build_command"

type OutputKind = Literal["esoterica", "deck"]

# A shape that belongs to esoterica
type Foreign = dict[str, object]


# ---------------------------------------------------------------------------
# assemble-pack/1
# ---------------------------------------------------------------------------

type Normalization = Literal["nfc", "lf", "rstrip", "squeeze-blank", "trim"]


class ExtractHatch(Strict):
    """A command whose standard output is the text, in place of an extractor"""

    untrusted_build_command: Text


def _extract(value: object) -> str:
    return tag("hatch") if isinstance(value, dict | ExtractHatch) else tag("term")


Extract = Annotated[
    Annotated[Extractor, Tag(tag("term"))] | Annotated[ExtractHatch, Tag(tag("hatch"))],
    Discriminator(_extract),
]


class BuildText(Strict):
    """One text"""

    input: Name
    extract: Extract
    normalize: list[Normalization]
    sha256: Sha256
    lines: Count
    parser: Parser
    spans: Include
    coverage: Literal["full", "partial"]
    drops: Include | None = None

    @model_validator(mode="after")
    def _drops_need_full_coverage(self) -> Self:
        if self.drops is not None and self.coverage == "partial":
            raise fail('drops need coverage = "full"', ("drops",))

        return self

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield ("spans",), self.spans
        if self.drops is not None:
            yield ("drops",), self.drops


class AssemblePack(Strict):
    builds: ClassVar[OutputKind] = "esoterica"

    method: Literal["assemble-pack/1"]
    meta: Foreign = Field(default_factory=dict)
    text: Annotated[list[BuildText], Field(min_length=1)]

    def reads(self) -> Iterator[tuple[Key, str]]:
        for i, text in enumerate(self.text):
            yield ("text", i, "input"), text.input

    def includes(self) -> Iterator[tuple[Key, str]]:
        for i, text in enumerate(self.text):
            for key, path in text.includes():
                yield ("text", i, *key), path


# ---------------------------------------------------------------------------
# assemble-deck/1
# ---------------------------------------------------------------------------


def _unique(heights: list[int]) -> list[int]:
    if len(set(heights)) != len(heights):
        raise fail("each height appears once")
    return heights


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
    format_ = value.get("format") if isinstance(value, dict) else getattr(value, "format", None)
    return tag(format_) if format_ in ("png", "webp") else None


def _known_format(value: object) -> object:
    # Settles the tag before the union sees it, so a bad format has its own message
    if isinstance(value, dict) and value.get("format") not in ("png", "webp"):
        at = ("format",)
        if "format" not in value:
            raise fail("required: png or webp", at)
        raise fail("must be png or webp", at)
    return value


Encoding = Annotated[
    Annotated[
        Annotated[PngEncoding, Tag(tag("png"))] | Annotated[WebpEncoding, Tag(tag("webp"))],
        Discriminator(_encoding),
    ],
    BeforeValidator(_known_format),
]


class Deck(Strict):
    """The [build.deck] table"""

    manifest: Include
    heights: Annotated[
        list[Annotated[int, Field(gt=0)]], Field(min_length=1), AfterValidator(_unique)
    ]
    files: list[Include] = Field(default_factory=list)
    encoding: Encoding | None = None
    """The author's default for how every height's images are encoded, which a builder may
    override. Without either, PNG at level 6. It changes the deck's file but not its content."""

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield ("manifest",), self.manifest
        for i, path in enumerate(self.files):
            yield ("files", i), path


class ImageSet(Strict):
    """The [[build.images]] table"""

    input: Name
    binding: Binding
    cards: Include


class AssembleDeck(Strict):
    builds: ClassVar[OutputKind] = "deck"

    method: Literal["assemble-deck/1"]
    deck: Deck
    images: Annotated[list[ImageSet], Field(min_length=1)]

    def reads(self) -> Iterator[tuple[Key, str]]:
        for i, images in enumerate(self.images):
            yield ("images", i, "input"), images.input

    def includes(self) -> Iterator[tuple[Key, str]]:
        for key, path in self.deck.includes():
            yield ("deck", *key), path
        for i, images in enumerate(self.images):
            yield ("images", i, "cards"), images.cards


# ---------------------------------------------------------------------------
# The hatch
# ---------------------------------------------------------------------------


class Hatch(Strict):
    """Commands instead of a table"""

    untrusted_build_command: Annotated[list[str], Field(min_length=1)]

    def reads(self) -> Iterator[tuple[Key, str]]:
        yield from ()

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield from ()


def _one_of(value: object) -> object:
    # Settles the tag before the union sees it, so each refusal has its own message
    if not isinstance(value, dict):
        return value

    if ("method" in value) == (HATCH in value):
        raise fail(f"[build] has exactly one of method or {HATCH}")

    if "method" in value and value["method"] not in terms(Method):
        raise fail(unknown(Method), ("method",))

    return value


def _method(value: object) -> str | None:
    if isinstance(value, Hatch) or (isinstance(value, dict) and HATCH in value):
        return tag("hatch")

    method = value.get("method") if isinstance(value, dict) else getattr(value, "method", None)

    return tag(method) if isinstance(method, str) else None


Build = Annotated[
    Annotated[
        Annotated[AssemblePack, Tag(tag("assemble-pack/1"))]
        | Annotated[AssembleDeck, Tag(tag("assemble-deck/1"))]
        | Annotated[Hatch, Tag(tag("hatch"))],
        Discriminator(_method),
    ],
    BeforeValidator(_one_of),
]
