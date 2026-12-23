"""Loading a recipe directory"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from lxx.recipes import cards, manifest
from lxx.recipes.cards import CardList
from lxx.recipes.rules import CheckedRecipe, check_card_lists, check_recipe
from lxx.recipes.spans import DropList, SpanList, parse_line_file
from lxx.recipes.toml import Finding, RecipeError, keypath


@dataclass(frozen=True, slots=True)
class LoadedRecipe:
    """A recipe whose every file has been read once, validated and checked"""

    directory: Path
    recipe: CheckedRecipe
    cards: dict[str, CardList]
    """Each image set's card list, by the name of the input it reads"""
    spans: dict[str, SpanList]
    """Each text's span file, by the name of the input it reads"""
    drops: dict[str, DropList]
    """Each text's drop file, if it has one, by the name of the input it reads"""


def parse(data: dict[str, object]) -> CheckedRecipe:
    """Parse a manifest read from TOML"""
    return check_recipe(manifest.validate(data))


def load(directory: Path) -> LoadedRecipe:
    """Read, validate and check a recipe directory, or raise every problem found in it"""
    return load_includes(directory, load_manifest(directory))


def load_manifest(directory: Path) -> CheckedRecipe:
    """Read, validate and check arcana-build.toml alone"""
    return parse(read_toml(directory, manifest.FILE))


def load_includes(directory: Path, recipe: CheckedRecipe) -> LoadedRecipe:
    """Read, validate and check every file a recipe's manifest names"""
    problems = [
        Finding("error", manifest.FILE, keypath(key), message)
        for key, path in recipe.includes()
        if (message := _include_problem(directory, path)) is not None
    ]

    if problems:
        raise RecipeError(problems)

    lists: dict[str, CardList] = {}
    for image_set in recipe.image_sets():
        try:
            lists[image_set.input] = cards.parse(
                read_toml(directory, image_set.cards), image_set.binding, file=image_set.cards
            )
        except RecipeError as exc:
            problems += exc.findings

    problems += check_card_lists(recipe, lists)

    spans: dict[str, SpanList] = {}
    drops: dict[str, DropList] = {}
    for text in recipe.texts():
        try:
            data = read_toml(directory, text.spans)
            spans[text.input] = parse_line_file(SpanList, data, text.spans)
        except RecipeError as exc:
            problems += exc.findings

        if text.drops is None:
            continue

        try:
            data = read_toml(directory, text.drops)
            drops[text.input] = parse_line_file(DropList, data, text.drops)
        except RecipeError as exc:
            problems += exc.findings

    if problems:
        raise RecipeError(problems)

    return LoadedRecipe(directory, recipe, lists, spans, drops)


def _include_problem(directory: Path, include: str) -> str | None:
    """Find problems with an include file"""
    path = directory

    for part in include.split("/"):
        path /= part
        if path.is_symlink():
            return "an included path doesn't pass through a symbolic link"

    if not path.exists():
        return "no such file in the recipe"

    if not path.is_file():
        return "not a regular file"

    return None


def read_toml(directory: Path, include: str) -> dict[str, object]:
    """Read a TOML file of the recipe, without checking what it holds"""
    try:
        text = (directory / include).read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise RecipeError([Finding("error", include, "-", "no such file")]) from None
    except UnicodeDecodeError:
        raise RecipeError([Finding("error", include, "-", "not UTF-8")]) from None

    try:
        return cast(dict[str, object], tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        message = f"not valid TOML (line {exc.lineno}, column {exc.colno})"
        raise RecipeError([Finding("error", include, "-", message)]) from None
