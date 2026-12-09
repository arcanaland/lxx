"""Reading a recipe directory: the manifest, its included paths and its card lists"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from lxx.recipes import cards, manifest
from lxx.recipes.build import AssembleDeck, ImageSet
from lxx.recipes.cards import CardList
from lxx.recipes.inputs import BuildLocal, Input
from lxx.recipes.manifest import Recipe
from lxx.recipes.toml import Finding, RecipeError, keypath


@dataclass(frozen=True, slots=True)
class Loaded:
    """A recipe whose every file has been read once and validated"""

    directory: Path
    recipe: Recipe
    cards: dict[str, CardList]
    """Each image set's card list, by the name of the input it reads"""


def load(directory: Path) -> Loaded:
    """Read and validate a recipe directory, or raise every problem found in it"""
    recipe = manifest.parse(_read(directory, manifest.FILE))

    problems = [
        Finding("error", manifest.FILE, keypath(key), message)
        for key, path in recipe.includes()
        if (message := _include_problem(directory, path)) is not None
    ]
    if problems:
        raise RecipeError(problems)

    lists: dict[str, CardList] = {}
    for images in _image_sets(recipe):
        try:
            lists[images.input] = _card_list(directory, images, recipe.named(images.input))
        except RecipeError as exc:
            problems += exc.findings
    problems += _repeated_identities(recipe, lists)
    if problems:
        raise RecipeError(problems)

    return Loaded(directory, recipe, lists)


def _include_problem(directory: Path, include: str) -> str | None:
    # The path's syntax is the model's. This is what only the directory can say.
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


def _read(directory: Path, include: str) -> dict[str, object]:
    try:
        text = (directory / include).read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise RecipeError([Finding("error", include, "-", "no such file")]) from None
    except UnicodeDecodeError:
        raise RecipeError([Finding("error", include, "-", "not UTF-8")]) from None
    try:
        return cast(dict[str, object], tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        # Its own message can quote the line, so only the position is kept
        message = f"not valid TOML (line {exc.lineno}, column {exc.colno})"
        raise RecipeError([Finding("error", include, "-", message)]) from None


def _image_sets(recipe: Recipe) -> list[ImageSet]:
    return recipe.build.images if isinstance(recipe.build, AssembleDeck) else []


def _card_list(directory: Path, images: ImageSet, source: Input) -> CardList:
    card_list = cards.parse(_read(directory, images.cards), images.binding, file=images.cards)
    # A fetched list's drops need the archive's images, which the build has
    if isinstance(source, BuildLocal) and (
        problems := cards.check_drops(card_list, "build-local", file=images.cards)
    ):
        raise RecipeError(problems)
    return card_list


def _repeated_identities(recipe: Recipe, lists: dict[str, CardList]) -> list[Finding]:
    """An entry's identity is in one image set's card list at most"""
    first: dict[tuple[str, str], int] = {}
    out = []
    for i, images in enumerate(_image_sets(recipe)):
        card_list = lists.get(images.input)
        if card_list is None:
            continue
        for table, entries in (("card", card_list.card), ("back", card_list.back)):
            for j, entry in enumerate(entries):
                if entry.identity in first:
                    message = f"also in the card list of build.images[{first[entry.identity]}]"
                    key = keypath((table, j, entry.name_field))
                    out.append(Finding("error", images.cards, key, message))
                else:
                    first[entry.identity] = i
    return out
