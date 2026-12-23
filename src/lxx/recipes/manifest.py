"""The arcana-build.toml manifest"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Final, Literal

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import AfterValidator, ConfigDict, Field, ValidationError

from lxx.recipes.build import (
    AssembleDeck,
    AssemblePack,
    Build,
    BuildText,
    ImageSet,
    OutputKind,
)
from lxx.recipes.inputs import Input
from lxx.recipes.toml import (
    Count,
    Finding,
    Key,
    RecipeError,
    Sha256,
    Strict,
    Text,
    fail,
    findings,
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

    # format matches ${REALM}/recipe/${KIND}-${SLUG}, and the rules check the kind
    identifier: Annotated[str, Field(pattern=r"^[^/\s]+/recipe/[A-Za-z0-9][A-Za-z0-9._-]*$")]
    summary: Text

    @property
    def slug(self) -> str:
        return self.identifier.rsplit("/", 1)[1]


class Output(Strict):
    kind: OutputKind
    # Its last segment names the files a build writes
    identifier: Annotated[str, Field(pattern=r"^([^\r\n]*/)?[A-Za-z0-9][A-Za-z0-9._-]*$")]
    # Free-form and never ordered, as in the deck and esoterica specifications
    version: Annotated[str, Field(pattern=r"^[^\r\n]+$")]

    @property
    def slug(self) -> str:
        return self.identifier.rsplit("/", 1)[-1]


class Requires(Strict):
    lxx: Annotated[str, AfterValidator(_specifier)]

    @property
    def specifier(self) -> SpecifierSet:
        return SpecifierSet(self.lxx)


# ---------------------------------------------------------------------------
# [expect]
# ---------------------------------------------------------------------------


class Expect(Strict):
    """The [expect] table"""

    # Open by design
    model_config = ConfigDict(extra="allow", frozen=True, strict=True)

    # pydantic's documented way to type the extra keys
    __pydantic_extra__: dict[str, Count] = Field(init=False)  # ty: ignore[incompatible-mutable-override]

    sha256: Sha256 | None = None
    content: Sha256 | None = None

    @property
    def counts(self) -> dict[str, int]:
        return dict(self.__pydantic_extra__)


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
        for key, name in self.build.reads():
            yield ("build", *key), name

    def image_sets(self) -> list[ImageSet]:
        """The method's image sets, if it reads any"""
        match self.build:
            case AssembleDeck(images=images):
                return images
            case _:
                return []

    def texts(self) -> list[BuildText]:
        """The method's texts, if it reads any"""
        match self.build:
            case AssemblePack(text=texts):
                return texts
            case _:
                return []

    def includes(self) -> Iterator[tuple[Key, str]]:
        """Each included path by its key"""
        for i, item in enumerate(self.input):
            for key, path in item.includes():
                yield ("input", i, *key), path

        for key, path in self.build.includes():
            yield ("build", *key), path


def check_format(data: dict[str, object]) -> Finding | None:
    """Make sure that the recipe has a 'format' key we support"""
    known = f"this tool supports format {FORMAT}"

    match data.get("format"):
        case None:
            message = f"{known} but no format value found"
        # bool before int, since True is an int equal to 1
        case bool():
            message = "format is a boolean but expected an integer"
        case int(value) if value == FORMAT:
            return None
        case int(value):
            message = f"{known} but format value {value} is unknown"
        case str():
            message = "format is a string but expected an integer"
        case float():
            message = "format is a float but expected an integer"
        case _:
            message = "format is a table, an array or a date but expected an integer"

    return Finding("error", FILE, "format", message)


def validate(data: dict[str, object]) -> Recipe:
    """The manifest's shape, read from TOML."""
    problem = check_format(data)

    if problem is not None:
        raise RecipeError([problem])

    try:
        return Recipe.model_validate(data)
    except ValidationError as exc:
        raise RecipeError(findings(exc, FILE)) from None
