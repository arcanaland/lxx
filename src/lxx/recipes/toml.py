"""Shared utils for recipe files"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Final, Literal, override

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from pydantic_core import PydanticCustomError

type Key = tuple[str | int, ...]


def fail(message: str, at: Key | None = None) -> PydanticCustomError:
    """A validation error, optionally at a key path below the value that raised it"""
    context: dict[str, object] = {"message": message}
    if at is not None:
        context["at"] = at
    return PydanticCustomError("lxx", "{message}", context)


class Strict(BaseModel):
    """A closed table whose values have exactly their TOML type"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# ---------------------------------------------------------------------------
# Value types
# ---------------------------------------------------------------------------


OUTPUT_DIR: Final = "dist"
"""The directory at a recipe's root for what's built from it, which is no part of the recipe"""


def is_recipe_path(path: PurePosixPath) -> bool:
    """Whether a path relative to a recipe's root is part of the recipe"""
    parts = path.parts
    return parts[:1] != (OUTPUT_DIR,) and not any(part.startswith(".") for part in parts)


def _include(value: str) -> str:
    # The path's own rules. Whether it names a file is the loader's to check.
    if not value or value.startswith("/") or "\\" in value:
        raise fail("an included path is relative, with / separators")
    parts = PurePosixPath(value).parts
    if ".." in parts:
        raise fail("an included path has no .. component")
    if any(part.startswith(".") for part in parts):
        raise fail("an included path has no component that starts with '.'")
    if not is_recipe_path(PurePosixPath(value)):
        raise fail(f"an included path isn't in {OUTPUT_DIR}/, which is for built files")
    return value


Text = Annotated[str, Field(min_length=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0)]
Include = Annotated[str, AfterValidator(_include)]


# ---------------------------------------------------------------------------
# Findings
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


def tag(name: str) -> str:
    """A union member's tag, which `findings` leaves out of a key path"""
    return f"<{name}>"


def _is_tag(part: str | int) -> bool:
    return isinstance(part, str) and part.startswith("<") and part.endswith(">")


def findings(exc: ValidationError, file: str) -> list[Finding]:
    """pydantic's errors as findings"""
    out = []

    for error in exc.errors(include_url=False):
        context = error.get("ctx") or {}
        at = context.get("at")
        extra: Key = (
            tuple(p for p in at if isinstance(p, str | int)) if isinstance(at, tuple) else ()
        )
        loc = tuple(p for p in (*error["loc"], *extra) if not _is_tag(p))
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
