"""The arcana-build.toml manifest"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Final, Literal, Self

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import AfterValidator, ConfigDict, Field, ValidationError, model_validator

from lxx.recipes.build import AssembleDeck, AssemblePack, Build
from lxx.recipes.inputs import BuildLocal, Input, Vendored
from lxx.recipes.toml import (
    SHA256,
    Count,
    Finding,
    Key,
    RecipeError,
    Strict,
    Text,
    fail,
    findings,
    keypath,
)

FILE: Final = "arcana-build.toml"
FORMAT: Final = 1


def _specifier(value: str) -> str:
    try:
        SpecifierSet(value)
    except InvalidSpecifier:
        raise fail("not a PEP 440 version specifier") from None
    return value


# ---------------------------------------------------------------------------
# The header
# ---------------------------------------------------------------------------


class RecipeHeader(Strict):
    release: Annotated[int, Field(ge=1)]

    # format matches ${REALM}/recipe/${SLUG}
    identifier: Annotated[str, Field(pattern=r"^[^/\s]+/recipe/[A-Za-z0-9][A-Za-z0-9._-]*$")]
    summary: Text

    @property
    def slug(self) -> str:
        return self.identifier.rsplit("/", 1)[1]


class Output(Strict):
    kind: Literal["esoterica", "deck"]
    identifier: Text
    # Dot-separated non-negative integers, compared as tuples, as reliquary orders them
    version: Annotated[str, Field(pattern=r"^[0-9]+(\.[0-9]+)*$")]


class Requires(Strict):
    lxx: Annotated[str, AfterValidator(_specifier)]

    @property
    def specifier(self) -> SpecifierSet:
        return SpecifierSet(self.lxx)


# ---------------------------------------------------------------------------
# [expect]
# ---------------------------------------------------------------------------


class Expect(Strict):
    """`sha256`, and any other key is a count of something in the output"""

    # Open by design: a pack's counts are dotted paths such as "passages.*"
    model_config = ConfigDict(extra="allow", frozen=True, strict=True)
    # pydantic's documented way to type the extra keys. ty reads it as narrowing a
    # mutable attribute, which it is, on a frozen model.
    __pydantic_extra__: dict[str, Count] = Field(init=False)  # ty: ignore[incompatible-mutable-override]

    sha256: SHA256 | None = None

    @property
    def counts(self) -> dict[str, int]:
        return dict(self.__pydantic_extra__)


DECK_COUNTS: Final = ("cards", "backs")


# ---------------------------------------------------------------------------
# The recipe
# ---------------------------------------------------------------------------

METHOD_BUILDS: Final = {"assemble-pack/1": "esoterica", "assemble-deck/1": "deck"}


class Recipe(Strict):
    format: Literal[1]
    recipe: RecipeHeader
    output: Output
    requires: Requires
    input: Annotated[list[Input], Field(min_length=1)]
    build: Build
    expect: Expect | None = None

    def named(self, name: str) -> Input:
        """The input with this name"""
        return next(item for item in self.input if item.name == name)

    def reads(self) -> Iterator[tuple[Key, str]]:
        """Each input the method reads, by the key that names it"""
        build = self.build
        if isinstance(build, AssemblePack):
            for i, text in enumerate(build.text):
                yield ("build", "text", i, "input"), text.input
        elif isinstance(build, AssembleDeck):
            for i, images in enumerate(build.images):
                yield ("build", "images", i, "input"), images.input

    def includes(self) -> Iterator[tuple[Key, str]]:
        """Each included path, by its key"""
        for i, item in enumerate(self.input):
            if isinstance(item, Vendored):
                yield ("input", i, "path"), item.path
        for key, path in self.build.includes():
            yield ("build", *key), path

    @model_validator(mode="after")
    def _across_tables(self) -> Self:
        self._names_are_unique()
        self._method_builds_the_output()
        self._reads_are_sound()
        self._accepted_fits_the_use()
        self._counts_fit_the_output()
        return self

    def _names_are_unique(self) -> None:
        first: dict[str, int] = {}
        for i, item in enumerate(self.input):
            if item.name in first:
                raise fail(
                    f"repeats the name of input[{first[item.name]}]", ("input", i, "name")
                )
            first[item.name] = i

    def _method_builds_the_output(self) -> None:
        method = getattr(self.build, "method", None)
        if method is not None and METHOD_BUILDS[method] != self.output.kind:
            message = f'{method} builds [output].kind = "{METHOD_BUILDS[method]}"'
            raise fail(message, ("build", "method"))

    def _reads_are_sound(self) -> None:
        names = {item.name for item in self.input}
        first: dict[str, Key] = {}
        for key, name in self.reads():
            if name not in names:
                raise fail("names no [[input]]", key)
            if name in first:
                raise fail(f"the input is already read at {keypath(first[name])}", key)
            first[name] = key
            if isinstance(self.named(name), Vendored):
                message = "a method reads a fetched or build-local input, never a vendored one"
                raise fail(message, key)

    def _accepted_fits_the_use(self) -> None:
        images = {name for key, name in self.reads() if key[1] == "images"}
        for i, item in enumerate(self.input):
            if not isinstance(item, BuildLocal):
                continue
            if item.name in images and item.accepted is not None:
                message = "an image input has no accepted: its cards are found by their binding"
                raise fail(message, ("input", i, "accepted"))
            if item.name not in images and item.accepted is None:
                raise fail("required, except on an image input", ("input", i, "accepted"))

    def _counts_fit_the_output(self) -> None:
        if self.expect is None or self.output.kind != "deck":
            return
        for key in self.expect.counts:
            if key not in DECK_COUNTS:
                raise fail("a deck's counts are cards and backs", ("expect", key))


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _describe(value: object) -> str:
    names: dict[type, str] = {str: "a string", float: "a float", bool: "a boolean"}
    return names.get(type(value), "a table or an array")


def check_format(data: dict[str, object]) -> Finding | None:
    """An unknown or missing `format` is refused by number, before any other key is read."""
    value = data.get("format")
    known_formats = f"this tool supports format {FORMAT}"

    if value is None:
        message = f"{known_formats} but no format value found"
    elif isinstance(value, bool) or not isinstance(value, int):
        message = f"format is {_describe(value)} but expected an integer"
    elif value != FORMAT:
        message = f"{known_formats} but format value {value} is unknown"
    else:
        return None

    return Finding("error", FILE, "format", message)


def parse(data: dict[str, object]) -> Recipe:
    """Parse the arcana-build.toml manifest as a dict to a Recipe."""
    problem = check_format(data)
    if problem is not None:
        raise RecipeError([problem])
    try:
        return Recipe.model_validate(data)
    except ValidationError as exc:
        raise RecipeError(findings(exc, FILE)) from None
