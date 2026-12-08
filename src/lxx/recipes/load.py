"""Read a recipe directory: its files, arcana-build.toml and every include

This is the edge. Past `inspect` and `load`, nothing sees a dict from tomllib.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from esoterica_corpus.manifest import Drops

from lxx.recipes.model import FILE, Finding, Key, Reader, Recipe, RecipeError, keypath, parse
from lxx.recipes.model import validator as model_validator
from lxx.spans import Spans

_spans = model_validator(Spans)
_drops = model_validator(Drops)


@dataclass(frozen=True, slots=True)
class Member:
    """A regular file in the recipe, as pack would publish it."""

    rel: str  # relative, with / separators
    path: Path


@dataclass(frozen=True, slots=True)
class Include:
    key: Key  # where arcana-build.toml names it
    rel: str
    path: Path


@dataclass(frozen=True, slots=True)
class Loaded:
    directory: Path
    recipe: Recipe
    includes: tuple[Include, ...]


@dataclass(frozen=True, slots=True)
class Inspection:
    """What `inspect` found: the recipe if it parsed, with its includes if they all
    resolved, its files, and every problem."""

    recipe: Recipe | None
    loaded: Loaded | None
    members: tuple[Member, ...]
    findings: tuple[Finding, ...]


def _error(file: str, message: str, key: str = "-") -> Finding:
    return Finding("error", file, key, message)


def hidden(rel: str) -> bool:
    return any(part.startswith(".") for part in rel.split("/"))


def members(directory: Path) -> tuple[list[Member], list[Finding]]:
    """Every regular file under `directory` except dot-paths (ADR-007 rule 4), sorted by
    the UTF-8 bytes of its path. A symlink or a special file anywhere is a finding."""
    found: list[Member] = []
    problems: list[Finding] = []
    for root, dirs, files in os.walk(directory, followlinks=False):
        base = Path(root)
        for name in sorted(dirs):
            path = base / name
            rel = path.relative_to(directory).as_posix()
            if hidden(rel):
                dirs.remove(name)
            elif path.is_symlink():
                dirs.remove(name)
                problems.append(_error(rel, "a symlink; a recipe holds none (ADR-007 rule 1)"))
        for name in files:
            path = base / name
            rel = path.relative_to(directory).as_posix()
            if hidden(rel):
                continue
            if path.is_symlink():
                problems.append(_error(rel, "a symlink; a recipe holds none (ADR-007 rule 1)"))
            elif path.is_file():
                found.append(Member(rel, path))
            else:
                problems.append(_error(rel, "not a regular file"))
    found.sort(key=lambda m: m.rel.encode("utf-8"))
    return found, problems


def read_toml(path: Path, rel: str) -> dict[str, object]:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise RecipeError([_error(rel, "not UTF-8 text")]) from None
    try:
        return cast(dict[str, object], tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        # tomllib names a line and column, never the text there
        raise RecipeError([_error(rel, f"not valid TOML: {exc}")]) from None


def _symlink_on_the_way(directory: Path, rel: str) -> bool:
    path = directory
    for part in rel.split("/"):
        path = path / part
        if path.is_symlink():
            return True
    return False


def _include(directory: Path, key: Key, rel: str, reader: Reader) -> Include:
    path = directory / rel
    where = keypath(key)
    if _symlink_on_the_way(directory, rel):
        raise RecipeError(
            [_error(FILE, "names a path through a symlink; a recipe holds none", where)]
        )
    if not path.exists():
        raise RecipeError([_error(FILE, "names a file that doesn't exist", where)])
    if not path.is_file():
        raise RecipeError([_error(FILE, "names something that isn't a regular file", where)])
    if reader != "bytes":
        data = read_toml(path, rel)
        if reader == "spans":
            _spans(data, rel)
        elif reader == "drops":
            _drops(data, rel)
    return Include(key, rel, path)


def inspect(directory: Path) -> Inspection:
    """Everything lint and pack need to know, with every problem as a finding."""
    if not directory.is_dir():
        return Inspection(None, None, (), (_error(str(directory), "not a directory"),))
    files, problems = members(directory)
    top = directory / FILE
    if top.is_symlink() or not top.is_file():
        if not top.is_symlink():
            problems.append(_error(FILE, "missing; a recipe directory has one at its root"))
        return Inspection(None, None, tuple(files), tuple(problems))

    try:
        recipe = parse(read_toml(top, FILE))
    except RecipeError as exc:
        return Inspection(None, None, tuple(files), (*problems, *exc.findings))

    includes: list[Include] = []
    broken: list[Finding] = []
    for key, rel, reader in recipe.includes():
        try:
            includes.append(_include(directory, key, rel, reader))
        except RecipeError as exc:
            broken.extend(exc.findings)
    loaded = None if broken else Loaded(directory, recipe, tuple(includes))
    return Inspection(recipe, loaded, tuple(files), (*problems, *broken))


def load(directory: Path) -> Loaded:
    """The recipe in `directory` with its includes resolved, or RecipeError."""
    result = inspect(directory)
    if result.loaded is None or result.findings:
        raise RecipeError(list(result.findings))
    return result.loaded
