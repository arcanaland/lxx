"""The schema of arcana-build.toml, format 1

Every table is frozen and refuses keys it doesn't know. `parse` checks `format`
before anything else, so a recipe from a later format is refused by number
rather than by whichever key it adds first.

No message here quotes a string value from a recipe: a CI log that prints a
finding mustn't carry text from the work. Messages name keys, counts and
lxx's own vocabulary.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Literal, override

from esoterica_corpus.manifest import NormalizeStep
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

FILE = "arcana-build.toml"
FORMAT = 1
HATCH = "untrusted-build-command"

# ---------------------------------------------------------------------------
# The vocabulary
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Term:
    # Whether this lxx has the code the term runs. The schema accepts every
    # known term either way, so a recipe can be written before its terms land.
    built: bool
    # For a binding: whether two builders holding the same input get the same
    # bytes. Only an exact binding can promise [expect].sha256.
    exact: bool = True


TERMS: dict[str, dict[str, Term]] = {
    "extract.step": {
        "plain/1": Term(built=True),  # esoterica's plain extractor
        "mobi6-html/1": Term(built=True),  # lxx.extractors.Mobi6Html
    },
    "binding": {
        "lxx-pixels/1": Term(built=False),  # the decoded-pixel hash
    },
    "build.parser": {
        "spans/1": Term(built=True),  # lxx.spans.SpanParser
    },
    "build.step": {
        "esoterica/1": Term(built=False),  # the lxx build TASK
        "deckle/1": Term(built=False),  # the deckle adapter
    },
}


def known(slot: str) -> str:
    return ", ".join(TERMS[slot])


def fail(message: str, at: tuple[str | int, ...] | None = None) -> PydanticCustomError:
    """A validation error with lxx's own message, optionally placed at a key path."""
    context: dict[str, object] = {"message": message}
    if at is not None:
        context["at"] = at
    return PydanticCustomError("lxx", "{message}", context)


def term(slot: str) -> AfterValidator:
    def check(value: str) -> str:
        if value not in TERMS[slot]:
            raise fail(f"unknown {slot} term; this lxx knows {known(slot)}")
        return value

    return AfterValidator(check)


# ---------------------------------------------------------------------------
# Field types
# ---------------------------------------------------------------------------


def _https(value: str) -> str:
    if (
        not value.startswith("https://")
        or len(value) == len("https://")
        or value != value.strip()
    ):
        raise fail("a URL starts with https://")
    return value


def _include(value: str) -> str:
    """A path the recipe names: relative, inside the directory, and packed."""
    if not value or value.startswith("/") or "\\" in value:
        raise fail("an included path is relative, with / separators")
    parts = PurePosixPath(value).parts
    if ".." in parts:
        raise fail("an included path has no .. component")
    if not parts or any(part.startswith(".") for part in parts):
        raise fail("an included path has no component starting with '.', which pack leaves out")
    return value


def _specifier(value: str) -> str:
    try:
        SpecifierSet(value)
    except InvalidSpecifier:
        raise fail("not a PEP 440 version specifier") from None
    return value


SHA256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")]
Count = Annotated[int, Field(ge=0)]
Text = Annotated[str, Field(min_length=1)]
Https = Annotated[str, AfterValidator(_https)]
Include = Annotated[str, AfterValidator(_include)]
Millimetres = Annotated[float, Field(gt=0)]
# A [build.meta] shape is esoterica's: passed on unchecked, narrowed by whoever reads it
Foreign = dict[str, object]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# ---------------------------------------------------------------------------
# The header
# ---------------------------------------------------------------------------


class RecipeHeader(Strict):
    # <realm>/recipe/<slug>. The slug names the packed zip, so it is a safe file name.
    identifier: Annotated[str, Field(pattern=r"^[^/\s]+/recipe/[A-Za-z0-9][A-Za-z0-9._-]*$")]
    release: Annotated[int, Field(ge=1)]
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
# [[input]]
# ---------------------------------------------------------------------------


class Extract(Strict):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, validate_by_name=False)

    step: Annotated[str, term("extract.step")] | None = None
    # One command whose stdout is the text. normalize and canonical still apply.
    untrusted_build_command: Annotated[str | None, Field(alias=HATCH)] = None
    normalize: list[NormalizeStep]

    @model_validator(mode="after")
    def step_or_hatch(self) -> Extract:
        if (self.step is None) == (self.untrusted_build_command is None):
            raise fail(f"extract has exactly one of `step` or `{HATCH}`")
        return self


class Canonical(Strict):
    sha256: SHA256
    lines: Count


class InputBase(Strict):
    name: Name
    # A text input
    extract: Extract | None = None
    canonical: Canonical | None = None
    # An image input
    binding: Annotated[str, term("binding")] | None = None
    cards: Include | None = None

    @model_validator(mode="after")
    def text_or_image(self) -> InputBase:
        if (self.extract is None) != (self.canonical is None):
            raise fail("`extract` and `canonical` come together or not at all")
        if (self.binding is None) != (self.cards is None):
            raise fail("`binding` and `cards` come together or not at all")
        if self.is_text and self.is_image:
            raise fail("an input yields text (`extract`) or images (`binding`), not both")
        return self

    @property
    def is_text(self) -> bool:
        return self.extract is not None

    @property
    def is_image(self) -> bool:
        return self.binding is not None


class FetchedInput(InputBase):
    kind: Literal["fetched"]
    url: Annotated[list[Https], Field(min_length=1)]
    sha256: SHA256
    size: Count


class Accepted(Strict):
    sha256: SHA256
    size: Count
    format: Text
    label: Text


class SuppliedInput(InputBase):
    kind: Literal["supplied"]
    accepted: Annotated[list[Accepted], Field(min_length=1)]

    @model_validator(mode="before")
    @classmethod
    def no_url(cls, data: object) -> object:
        # Its own message rather than "extra inputs": if a URL existed, the
        # input would be `fetched`
        if isinstance(data, dict) and "url" in data:
            raise fail("a supplied input has no URL", ("url",))
        return data


class VendoredInput(InputBase):
    kind: Literal["vendored"]
    path: Include
    sha256: SHA256


KINDS = ("fetched", "supplied", "vendored")


def _kind(value: object) -> str | None:
    kind: object = (
        value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
    )
    return kind if isinstance(kind, str) and kind in KINDS else None


Input = Annotated[
    Annotated[FetchedInput, Tag("fetched")]
    | Annotated[SuppliedInput, Tag("supplied")]
    | Annotated[VendoredInput, Tag("vendored")],
    Discriminator(
        _kind,
        custom_error_type="lxx",
        custom_error_message=f"an input's `kind` is one of {', '.join(KINDS)}",
    ),
]


# ---------------------------------------------------------------------------
# [build]
# ---------------------------------------------------------------------------


class EsotericaBuild(Strict):
    step: Literal["esoterica/1"]
    parser: Annotated[str, term("build.parser")]
    spans: Include
    drops: Include | None = None
    meta: Foreign = {}


class DeckleBuild(Strict):
    step: Literal["deckle/1"]
    card_height_mm: Millimetres
    corner_radius_mm: Millimetres | None = None
    deck: Include
    files: list[Include] = []


class HatchBuild(Strict):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, validate_by_name=False)

    untrusted_build_command: Annotated[list[str], Field(alias=HATCH, min_length=1)]


def _step(value: object) -> str | None:
    if isinstance(value, HatchBuild) or (isinstance(value, dict) and HATCH in value):
        return "hatch"
    step: object = (
        value.get("step") if isinstance(value, dict) else getattr(value, "step", None)
    )
    return step if isinstance(step, str) and step in TERMS["build.step"] else None


Build = Annotated[
    Annotated[EsotericaBuild, Tag("esoterica/1")]
    | Annotated[DeckleBuild, Tag("deckle/1")]
    | Annotated[HatchBuild, Tag("hatch")],
    Discriminator(_step),
]


# ---------------------------------------------------------------------------
# [expect]
# ---------------------------------------------------------------------------


class Expect(BaseModel):
    """`sha256`, and any other key is a count.

    Its keys are open by design: an esoterica pack's counts go to esoterica's
    `expected`, so `"passages.*" = 312` is legal. Each one is still typed.
    """

    model_config = ConfigDict(extra="allow", frozen=True, strict=True)
    # pydantic's documented way to type extra keys. ty reads it as narrowing a
    # mutable attribute, which it is, on a frozen model.
    __pydantic_extra__: dict[str, Count] = Field(init=False)  # ty: ignore[incompatible-mutable-override]

    sha256: SHA256 | None = None

    @property
    def counts(self) -> dict[str, int]:
        return dict(self.__pydantic_extra__)


DECK_COUNTS = ("cards", "backs")


# ---------------------------------------------------------------------------
# The recipe
# ---------------------------------------------------------------------------

type Reader = Literal["bytes", "toml", "spans", "drops"]
type Key = tuple[str | int, ...]


class Recipe(Strict):
    format: Literal[1]
    recipe: RecipeHeader
    output: Output
    requires: Requires
    input: Annotated[list[Input], Field(min_length=1)]
    build: Build
    expect: Expect | None = None

    @field_validator("build", mode="before")
    @classmethod
    def known_step(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        if ("step" in value) == (HATCH in value):
            raise fail(f"[build] has exactly one of `step` or `{HATCH}`")
        if "step" in value and value["step"] not in TERMS["build.step"]:
            raise fail(
                f"unknown build.step term; this lxx knows {known('build.step')}", ("step",)
            )
        return value

    @model_validator(mode="after")
    def consistent(self) -> Recipe:
        seen: set[str] = set()
        for index, item in enumerate(self.input):
            if item.name in seen:
                raise fail(
                    "input names are unique, and this one repeats an earlier one",
                    ("input", index, "name"),
                )
            seen.add(item.name)

        build = self.build
        if isinstance(build, EsotericaBuild):
            if self.output.kind != "esoterica":
                raise fail(
                    'the esoterica/1 step builds [output].kind = "esoterica"', ("build", "step")
                )
            if not any(item.is_text for item in self.input):
                raise fail(
                    "the esoterica/1 step needs a text input (`extract` and `canonical`)",
                    ("build", "step"),
                )
        elif isinstance(build, DeckleBuild):
            if self.output.kind != "deck":
                raise fail('the deckle/1 step builds [output].kind = "deck"', ("build", "step"))
            if not any(item.is_image for item in self.input):
                raise fail(
                    "the deckle/1 step needs an image input (`binding` and `cards`)",
                    ("build", "step"),
                )

        if self.expect is not None and self.output.kind == "deck":
            for key in self.expect.counts:
                if key not in DECK_COUNTS:
                    raise fail(
                        "a deck recipe expects only `cards`, `backs` and `sha256`",
                        ("expect", key),
                    )
        return self

    def includes(self) -> Iterator[tuple[Key, str, Reader]]:
        """Every path the recipe names, where it names it, and how to read it."""
        for index, item in enumerate(self.input):
            if isinstance(item, VendoredInput):
                yield ("input", index, "path"), item.path, "bytes"
            if item.cards is not None:
                yield ("input", index, "cards"), item.cards, "toml"
        build = self.build
        if isinstance(build, EsotericaBuild):
            yield ("build", "spans"), build.spans, "spans"
            if build.drops is not None:
                yield ("build", "drops"), build.drops, "drops"
        elif isinstance(build, DeckleBuild):
            yield ("build", "deck"), build.deck, "bytes"
            for index, path in enumerate(build.files):
                yield ("build", "files", index), path, "bytes"

    def hatches(self) -> Iterator[Key]:
        """Where each untrusted-build-command sits."""
        for index, item in enumerate(self.input):
            if item.extract is not None and item.extract.untrusted_build_command is not None:
                yield ("input", index, "extract", HATCH)
        if isinstance(self.build, HatchBuild):
            yield ("build", HATCH)

    @property
    def supplied(self) -> bool:
        return any(isinstance(item, SuppliedInput) for item in self.input)

    @property
    def exact(self) -> bool:
        """Whether every input is bound exactly, so the build's bytes are fixed."""
        return all(
            TERMS["binding"][item.binding].exact
            for item in self.input
            if item.binding is not None
        ) and all(item.canonical is not None for item in self.input if item.is_text)


# ---------------------------------------------------------------------------
# Findings and parsing
# ---------------------------------------------------------------------------

Level = Literal["error", "warning"]
_BARE = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
_QUOTABLE = _BARE | frozenset(".*")


def keypath(key: Key) -> str:
    """A TOML key path. A key that could be prose is shown as "…", never quoted."""
    out = ""
    for part in key:
        if isinstance(part, int):
            out += f"[{part}]"
            continue
        if part and len(part) <= 64 and set(part) <= _BARE:
            shown = part
        elif part and len(part) <= 64 and set(part) <= _QUOTABLE:
            shown = f'"{part}"'
        else:
            shown = '"…"'
        out += f".{shown}" if out else shown
    return out or "-"


@dataclass(frozen=True, slots=True)
class Finding:
    level: Level
    file: str
    key: str
    message: str

    @override
    def __str__(self) -> str:
        return f"{self.level}: {self.file}: {self.key}: {self.message}"


class RecipeError(Exception):
    def __init__(self, findings: list[Finding]) -> None:
        super().__init__("\n".join(str(f) for f in findings))
        self.findings = findings


# A union's tag appears in pydantic's location. It's noise in a key path.
_TAGS = frozenset({*KINDS, *TERMS["build.step"], "hatch"})


def _location(loc: tuple[str | int, ...]) -> Key:
    out: list[str | int] = []
    for index, part in enumerate(loc):
        after_union = (index == 2 and loc[0] == "input") or (index == 1 and loc[0] == "build")
        if after_union and part in _TAGS:
            continue
        out.append(part)
    return tuple(out)


def findings(exc: ValidationError, file: str) -> list[Finding]:
    """pydantic's errors as findings, without the input values pydantic may quote."""
    out = []
    for error in exc.errors(include_url=False):
        context = error.get("ctx") or {}
        at = context.get("at")
        # `at` is relative to where pydantic placed the error
        extra: Key = (
            tuple(p for p in at if isinstance(p, str | int)) if isinstance(at, tuple) else ()
        )
        loc = (*_location(error["loc"]), *extra)
        if error["type"] == "lxx":
            message = error["msg"]
        elif error["type"] == "extra_forbidden":
            message = "this lxx knows no such key"
        elif error["type"] == "missing":
            message = "required"
        else:
            message = _scrub(error["msg"], error["input"])
        out.append(Finding("error", file, keypath(loc), message))
    return out


def _scrub(message: str, value: object) -> str:
    message = message.removeprefix("Value error, ")
    if isinstance(value, str) and value and value in message:
        message = message.replace(value, "…")
    return message


def _describe(value: object) -> str:
    names: dict[type, str] = {str: "a string", float: "a float", bool: "a boolean"}
    return names.get(type(value), "a table or an array")


def check_format(data: dict[str, object]) -> Finding | None:
    """An unknown or missing `format` is refused by number, before any other key is read."""
    value = data.get("format")
    known_formats = f"this lxx reads format {FORMAT}"
    if value is None:
        message = f"`format` is missing; {known_formats}"
    elif isinstance(value, bool) or not isinstance(value, int):
        message = f"`format` is {_describe(value)}, not an integer; {known_formats}"
    elif value != FORMAT:
        message = f"format {value} is unknown; {known_formats}"
    else:
        return None
    return Finding("error", FILE, "format", message)


def parse(data: dict[str, object]) -> Recipe:
    """A recipe from the TOML of arcana-build.toml, or RecipeError."""
    problem = check_format(data)
    if problem is not None:
        raise RecipeError([problem])
    try:
        return Recipe.model_validate(data)
    except ValidationError as exc:
        raise RecipeError(findings(exc, FILE)) from None


def validator[M: BaseModel](model: type[M]) -> Callable[[dict[str, object], str], M]:
    """Validate an included file's TOML with `model`, as findings in that file."""

    def check(data: dict[str, object], file: str) -> M:
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise RecipeError(findings(exc, file)) from None

    return check
