"""[build]: the method that turns the inputs into the package, or a hatch in its place"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Discriminator,
    Field,
    Tag,
    model_validator,
)

from lxx.recipes.inputs import Name
from lxx.recipes.terms import TERMS, term, unknown
from lxx.recipes.toml import SHA256, Count, Include, Key, Strict, Text, fail, tag

HATCH: Final = "untrusted_build_command"

# A shape that belongs to esoterica: handed on unchecked, narrowed by whoever reads it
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
    Annotated[str, term("extract"), Tag(tag("term"))]
    | Annotated[ExtractHatch, Tag(tag("hatch"))],
    Discriminator(_extract),
]


class BuildText(Strict):
    """One text: its input, how it's extracted, its canonical text, and its span files"""

    input: Name
    extract: Extract
    normalize: list[Normalization]
    sha256: SHA256
    lines: Count
    parser: Annotated[str, term("parser")]
    spans: Include
    coverage: Literal["full", "partial"]
    drops: Include | None = None

    @model_validator(mode="after")
    def _drops_need_full_coverage(self) -> Self:
        if self.drops is not None and self.coverage == "partial":
            raise fail(
                'drops need coverage = "full", since nothing checks a partial text', ("drops",)
            )
        return self

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield ("spans",), self.spans
        if self.drops is not None:
            yield ("drops",), self.drops


class AssemblePack(Strict):
    method: Literal["assemble-pack/1"]
    meta: Foreign = Field(default_factory=dict)
    text: Annotated[list[BuildText], Field(min_length=1)]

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


class Deck(Strict):
    """[build.deck]: the manifest, the files copied with it, and the heights it's written at"""

    manifest: Include
    heights: Annotated[
        list[Annotated[int, Field(gt=0)]], Field(min_length=1), AfterValidator(_unique)
    ]
    files: list[Include] = Field(default_factory=list)

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield ("manifest",), self.manifest
        for i, path in enumerate(self.files):
            yield ("files", i), path


class ImageSet(Strict):
    """[[build.images]]: an input's images, identified by a binding and listed in a card list"""

    input: Name
    binding: Annotated[str, term("binding")]
    cards: Include


class AssembleDeck(Strict):
    method: Literal["assemble-deck/1"]
    deck: Deck
    images: Annotated[list[ImageSet], Field(min_length=1)]

    def includes(self) -> Iterator[tuple[Key, str]]:
        for key, path in self.deck.includes():
            yield ("deck", *key), path
        for i, images in enumerate(self.images):
            yield ("images", i, "cards"), images.cards


# ---------------------------------------------------------------------------
# The hatch, and the union
# ---------------------------------------------------------------------------


class Hatch(Strict):
    """Commands run in place of a method. A hatch has no subtables"""

    untrusted_build_command: Annotated[list[str], Field(min_length=1)]

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield from ()


def _one_of(value: object) -> object:
    # Settles the tag before the union sees it, so each refusal has its own message
    if not isinstance(value, dict):
        return value
    if ("method" in value) == (HATCH in value):
        raise fail(f"[build] has exactly one of method or {HATCH}")
    if "method" in value and value["method"] not in TERMS["method"]:
        raise fail(unknown("method"), ("method",))
    return value


def _method(value: object) -> str | None:
    if isinstance(value, Hatch) or (isinstance(value, dict) and HATCH in value):
        return tag("hatch")
    method = value.get("method") if isinstance(value, dict) else getattr(value, "method", None)
    return tag(method) if isinstance(method, str) else None


type Method = AssemblePack | AssembleDeck | Hatch

Build = Annotated[
    Annotated[
        Annotated[AssemblePack, Tag(tag("assemble-pack/1"))]
        | Annotated[AssembleDeck, Tag(tag("assemble-deck/1"))]
        | Annotated[Hatch, Tag(tag("hatch"))],
        Discriminator(_method),
    ],
    BeforeValidator(_one_of),
]
