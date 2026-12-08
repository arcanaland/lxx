"""The arcana-build.toml schema"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal, override

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from pydantic_core import PydanticCustomError

FILE = "arcana-build.toml"
FORMAT = 1


def fail(message: str, at: tuple[str | int, ...] | None = None) -> PydanticCustomError:
    """A validation error"""
    context: dict[str, object] = {"message": message}
    if at is not None:
        context["at"] = at
    return PydanticCustomError("lxx", "{message}", context)


# ---------------------------------------------------------------------------
# Field types
# ---------------------------------------------------------------------------


def _specifier(value: str) -> str:
    try:
        SpecifierSet(value)
    except InvalidSpecifier:
        raise fail("not a PEP 440 version specifier") from None
    return value


Text = Annotated[str, Field(min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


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
# The recipe
# ---------------------------------------------------------------------------

type Key = tuple[str | int, ...]


class Recipe(Strict):
    format: Literal[1]
    recipe: RecipeHeader
    output: Output
    requires: Requires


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


def findings(exc: ValidationError, file: str) -> list[Finding]:
    """pydantic's errors as findings"""
    out = []

    for error in exc.errors(include_url=False):
        context = error.get("ctx") or {}
        at = context.get("at")
        extra: Key = (
            tuple(p for p in at if isinstance(p, str | int)) if isinstance(at, tuple) else ()
        )
        loc = (*error["loc"], *extra)
        if error["type"] == "lxx":
            message = error["msg"]
        elif error["type"] == "extra_forbidden":
            message = "unknown key"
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
