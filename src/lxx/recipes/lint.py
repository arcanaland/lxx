"""Checking a recipe before it's published

A finding names a file and a key path but never quotes a value from the recipe, so a CI log
can't carry text from the work it builds.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterator
from importlib import metadata
from pathlib import Path
from typing import Final

from packaging.version import Version

from lxx.recipes import manifest
from lxx.recipes.build import HATCH, AssembleDeck, AssemblePack, ExtractHatch, Hatch
from lxx.recipes.inputs import BuildLocal
from lxx.recipes.load import load_includes, load_manifest, read_toml
from lxx.recipes.manifest import Recipe
from lxx.recipes.package import PackageFile, scan_package
from lxx.recipes.toml import Finding, Key, Level, RecipeError, keypath

MAX_STRING: Final = 280
"""A longer string is taken for text from the work"""

# A sha256 is 64 characters and passes
_ENCODED: Final = re.compile(r"[A-Za-z0-9+/]{100,}")


def lint_recipe(
    directory: Path, *, strict: bool = False, input_names: Collection[str] | None = None
) -> list[Finding]:
    """Every problem found in a recipe directory

    `input_names` are the base names of the builder's own files, which a recipe must not hold.
    """
    files, found = scan_package(directory)
    recipe: Recipe | None = None

    try:
        recipe = checked = load_manifest(directory)
        load_includes(directory, checked)
    except RecipeError as exc:
        found += exc.findings

    for file in files:
        found += _file_problems(directory, file)

    if recipe is not None:
        for rule in RULES:
            found += rule(recipe)
        found += _hatches(recipe, "error" if strict else "warning")
        found += _unreferenced(recipe, files)

        if any(isinstance(item, BuildLocal) for item in recipe.input):
            found += _text_problems(directory, files, input_names)

    # The loader and the file checks can report the same problem
    return list(dict.fromkeys(found))


def has_errors(findings: list[Finding]) -> bool:
    return any(finding.level == "error" for finding in findings)


# ---------------------------------------------------------------------------
# Every file
# ---------------------------------------------------------------------------


def _file_problems(directory: Path, file: PackageFile) -> Iterator[Finding]:
    name, path = file

    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        yield Finding("error", name, "-", "not UTF-8")
        return

    for number, line in enumerate(text.split("\n"), 1):
        if _ENCODED.search(line):
            message = "100 or more base64 characters in a row: a recipe holds no encoded data"
            yield Finding("error", name, f"line {number}", message)

    if _is_toml(name):
        try:
            read_toml(directory, name)
        except RecipeError as exc:
            yield from exc.findings


def _is_toml(name: str) -> bool:
    return name.endswith(".toml")


def _unreferenced(recipe: Recipe, files: list[PackageFile]) -> Iterator[Finding]:
    referenced = {manifest.FILE, *(path for _, path in recipe.includes())}

    for name, _ in files:
        if name not in referenced:
            yield Finding("warning", name, "-", "nothing references this file; pack ships it")


# ---------------------------------------------------------------------------
# The manifest
# ---------------------------------------------------------------------------


def _finding(level: Level, key: Key, message: str) -> Finding:
    return Finding(level, manifest.FILE, keypath(key), message)


def _hatches(recipe: Recipe, level: Level) -> Iterator[Finding]:
    message = "lint can't check a command, or a script it runs, for text from the work"

    match recipe.build:
        case Hatch():
            yield _finding(level, ("build", HATCH), message)

    for i, text in enumerate(recipe.texts()):
        match text.extract:
            case ExtractHatch():
                yield _finding(level, ("build", "text", i, "extract", HATCH), message)


def requires_admits_this_lxx(recipe: Recipe) -> Iterator[Finding]:
    running = Version(metadata.version("lxx"))

    if not recipe.requires.specifier.contains(running, prereleases=True):
        yield _finding("warning", ("requires", "lxx"), f"excludes this lxx, {running}")


def content_is_stated(recipe: Recipe) -> Iterator[Finding]:
    """An exact recipe states what it builds"""
    # Every extractor and binding in format 1 is exact. A build hatch may not be.
    expect = recipe.expect
    message = "required to publish a recipe whose pins are all exact"

    match recipe.build:
        case AssemblePack() if expect is None or expect.sha256 is None:
            yield _finding("error", ("expect", "sha256"), message)
        case AssembleDeck() if expect is None or expect.content is None:
            yield _finding("error", ("expect", "content"), message)


def inputs_are_read(recipe: Recipe) -> Iterator[Finding]:
    match recipe.build:
        case Hatch():
            # Its commands can read every input
            return

    read = {name for _, name in recipe.reads()}

    for i, item in enumerate(recipe.input):
        if item.name not in read:
            yield _finding("warning", ("input", i), "the build method doesn't read this input")


RULES: Final[tuple[Callable[[Recipe], Iterator[Finding]], ...]] = (
    requires_admits_this_lxx,
    content_is_stated,
    inputs_are_read,
)


# ---------------------------------------------------------------------------
# Text from a work the builder owns
# ---------------------------------------------------------------------------


def _text_problems(
    directory: Path, files: list[PackageFile], input_names: Collection[str] | None
) -> Iterator[Finding]:
    if input_names is None:
        message = "no index of the input directory, so file names weren't checked against it"
        yield Finding("note", manifest.FILE, "-", message)

    for name, _ in files:
        if not _is_toml(name):
            message = "not TOML, so lint can't check it for text from the work"
            yield Finding("warning", name, "-", message)
            continue

        try:
            data = read_toml(directory, name)
        except RecipeError:
            # Already reported
            continue

        for key, value in _strings(data):
            if len(value) > MAX_STRING:
                message = f"{len(value)} characters, over the {MAX_STRING} a string may have"
                yield Finding("error", name, keypath(key), message)

            if input_names is not None and value in input_names:
                message = "the name of a file in the input directory"
                # A key can be the name itself, so it's shown as "…"
                shown = tuple("" if part in input_names else part for part in key)
                yield Finding("error", name, keypath(shown), message)


def _strings(value: object, at: Key = ()) -> Iterator[tuple[Key, str]]:
    """Every key and string value in TOML, by its key path"""
    match value:
        case str():
            yield at, value
        case dict():
            for name, inner in value.items():
                key = (*at, str(name))
                yield key, str(name)
                yield from _strings(inner, key)
        case list():
            for i, inner in enumerate(value):
                yield from _strings(inner, (*at, i))
