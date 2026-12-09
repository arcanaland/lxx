"""[[input]]: what a build reads, and where it comes from"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Literal, get_args, override

from pydantic import AfterValidator, BeforeValidator, Discriminator, Field, Tag, model_validator

from lxx.recipes.toml import Count, Include, Key, Sha256, Strict, Text, fail, tag


def _https(value: str) -> str:
    if not value.startswith("https://") or value == "https://" or value != value.strip():
        raise fail("a URL starts with https://")
    return value


Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")]
Https = Annotated[str, AfterValidator(_https)]


class InputBase(Strict):
    name: Name

    def includes(self) -> Iterator[tuple[Key, str]]:
        yield from ()


class Fetched(InputBase):
    """A file the builder downloads, checked by its hash"""

    kind: Literal["fetched"]
    url: Annotated[list[Https], Field(min_length=1)]
    sha256: Sha256
    size: Count


class Accepted(Strict):
    """A file known to hold a build-local input"""

    sha256: Sha256
    size: Count
    format: Text
    label: Text | None = None


class BuildLocal(InputBase):
    """Something the builder provides, such as a work they own, checked by its pin"""

    kind: Literal["build-local"]
    label: Text
    # Refused on an image input and required on any other, which the recipe decides
    accepted: Annotated[list[Accepted], Field(min_length=1)] | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_url(cls, data: object) -> object:
        # Its own message, not "unknown key": an input with a URL is a fetched one
        if isinstance(data, dict) and "url" in data:
            raise fail("a build-local input has no url; use a fetched input", ("url",))
        return data


class Vendored(InputBase):
    """A file shipped in the recipe, which only a hatch reads"""

    kind: Literal["vendored"]
    path: Include
    sha256: Sha256

    @override
    def includes(self) -> Iterator[tuple[Key, str]]:
        yield ("path",), self.path


type Kind = Literal["fetched", "build-local", "vendored"]


def _known_kind(value: object) -> object:
    # Settles the tag before the union sees it, so the refusal names the key
    kinds = tuple(str(kind) for kind in get_args(Kind.__value__))
    if isinstance(value, dict) and value.get("kind") not in kinds:
        raise fail(f"an input's kind is one of {', '.join(kinds)}", ("kind",))
    return value


def _kind(value: object) -> str | None:
    kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
    return tag(kind) if isinstance(kind, str) else None


Input = Annotated[
    Annotated[
        Annotated[Fetched, Tag(tag("fetched"))]
        | Annotated[BuildLocal, Tag(tag("build-local"))]
        | Annotated[Vendored, Tag(tag("vendored"))],
        Discriminator(_kind),
    ],
    BeforeValidator(_known_kind),
]
