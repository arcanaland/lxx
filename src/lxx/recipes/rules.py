"""The rules that span tables and files, which no one table can check alone"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from pathlib import PurePosixPath
from typing import Final, NewType

from lxx.recipes import cards, manifest
from lxx.recipes.build import AssembleDeck, AssemblePack
from lxx.recipes.cards import CardList
from lxx.recipes.inputs import BuildLocal, Vendored
from lxx.recipes.manifest import Recipe
from lxx.recipes.toml import Finding, Key, RecipeError, keypath

CheckedRecipe = NewType("CheckedRecipe", Recipe)
"""A recipe that has passed every rule here."""


def _error(key: Key, message: str) -> Finding:
    return Finding("error", manifest.FILE, keypath(key), message)


# ---------------------------------------------------------------------------
# arcana-build.toml
# ---------------------------------------------------------------------------


def unique_names(recipe: Recipe) -> Iterator[Finding]:
    first: dict[str, int] = {}
    for i, item in enumerate(recipe.input):
        if item.name in first:
            yield _error(("input", i, "name"), f"repeats the name of input[{first[item.name]}]")
        else:
            first[item.name] = i


def method_builds_the_output(recipe: Recipe) -> Iterator[Finding]:
    # A hatch builds whatever [output] says
    match recipe.build:
        case AssemblePack() | AssembleDeck() as build if build.builds != recipe.output.kind:
            message = f'{build.method} builds [output].kind = "{build.builds}"'
            yield _error(("build", "method"), message)


def identifier_names_the_kind(recipe: Recipe) -> Iterator[Finding]:
    """A deck and its book often share a slug, so the kind keeps their recipes apart"""
    prefix = f"{recipe.output.kind}-"
    slug = recipe.recipe.slug
    if not slug.startswith(prefix) or slug == prefix:
        message = f"must end in /recipe/{prefix}<slug>, to match [output].kind"
        yield _error(("recipe", "identifier"), message)


def reads_are_sound(recipe: Recipe) -> Iterator[Finding]:
    """Each input a method names exists, is named once, and isn't vendored"""
    names = {item.name for item in recipe.input}
    first: dict[str, Key] = {}
    for key, name in recipe.reads():
        if name not in names:
            yield _error(key, "names no [[input]]")
            continue
        if name in first:
            yield _error(key, f"the input is already read at {keypath(first[name])}")
            continue
        first[name] = key
        match recipe.named(name):
            case Vendored():
                message = "a method reads a fetched or build-local input, never a vendored one"
                yield _error(key, message)


def accepted_fits_the_use(recipe: Recipe) -> Iterator[Finding]:
    """An `accepted` entry is refused on a build-local image input and required on any other"""
    images = {image_set.input for image_set in recipe.image_sets()}
    for i, item in enumerate(recipe.input):
        key = ("input", i, "accepted")
        match item:
            case BuildLocal(name=name, accepted=[*_]) if name in images:
                yield _error(
                    key, "an image input has no accepted: its cards are found by their binding"
                )
            case BuildLocal(name=name, accepted=None) if name not in images:
                yield _error(key, "required, except on an image input")


def counts_fit_the_output(recipe: Recipe) -> Iterator[Finding]:
    if recipe.expect is None or recipe.output.kind != "deck":
        return

    for key in recipe.expect.counts:
        if key not in ("cards", "backs"):
            yield _error(("expect", key), "a deck's counts are cards and backs")


def expect_fits_the_method(recipe: Recipe) -> Iterator[Finding]:
    """A pack is checked by its file's hash, and a deck by its content digest"""
    if recipe.expect is None:
        return

    match recipe.build:
        case AssembleDeck() if recipe.expect.sha256 is not None:
            yield _error(("expect", "sha256"), "a deck is checked by [expect].content")
        case AssemblePack() if recipe.expect.content is not None:
            yield _error(("expect", "content"), "[expect].content is for decks")


def deck_files_fit(recipe: Recipe) -> Iterator[Finding]:
    """A deck's extra files leave alone what the build writes, and fit in its content digest"""
    match recipe.build:
        case AssembleDeck(deck=deck):
            pass
        case _:
            return

    written = {"deck.toml", "mimetype", *(f"h{height}" for height in deck.heights)}
    first: dict[str, int] = {}

    for i, path in enumerate(deck.files):
        key: Key = ("build", "deck", "files", i)

        if path in first:
            yield _error(key, f"repeats build.deck.files[{first[path]}]")
            continue

        first[path] = i

        if PurePosixPath(path).parts[0] in written:
            yield _error(key, "would overwrite a file the build writes")

        if " " in path or "\n" in path:
            yield _error(key, "a path in a deck can't hold a space or a line feed")


RULES: Final[tuple[Callable[[Recipe], Iterator[Finding]], ...]] = (
    unique_names,
    method_builds_the_output,
    identifier_names_the_kind,
    reads_are_sound,
    accepted_fits_the_use,
    counts_fit_the_output,
    expect_fits_the_method,
    deck_files_fit,
)


def check_recipe(recipe: Recipe) -> CheckedRecipe:
    """Check the recipe and wrap it"""
    problems = [finding for rule in RULES for finding in rule(recipe)]

    if problems:
        raise RecipeError(problems)

    return CheckedRecipe(recipe)


# ---------------------------------------------------------------------------
# The card lists
# ---------------------------------------------------------------------------


def build_local_lists_have_no_drops(
    recipe: Recipe, lists: Mapping[str, CardList]
) -> Iterator[Finding]:
    # A fetched list's drops need the archive's images, which only the build has
    for image_set in recipe.image_sets():
        card_list = lists.get(image_set.input)
        match recipe.named(image_set.input):
            case BuildLocal() if card_list is not None:
                yield from cards.check_drops(card_list, "build-local", file=image_set.cards)


def identities_are_in_one_list(
    recipe: Recipe, lists: Mapping[str, CardList]
) -> Iterator[Finding]:
    first: dict[tuple[str, str], int] = {}
    for i, image_set in enumerate(recipe.image_sets()):
        card_list = lists.get(image_set.input)
        if card_list is None:
            continue
        for table, entries in (("card", card_list.card), ("back", card_list.back)):
            for j, entry in enumerate(entries):
                if entry.identity in first:
                    message = f"also in the card list of build.images[{first[entry.identity]}]"
                    key = keypath((table, j, entry.name_field))
                    yield Finding("error", image_set.cards, key, message)
                else:
                    first[entry.identity] = i


CARD_LIST_RULES: Final[
    tuple[Callable[[Recipe, Mapping[str, CardList]], Iterator[Finding]], ...]
] = (build_local_lists_have_no_drops, identities_are_in_one_list)


def check_card_lists(recipe: CheckedRecipe, lists: Mapping[str, CardList]) -> list[Finding]:
    """Every problem among a checked recipe's card lists, taken together"""
    return [finding for rule in CARD_LIST_RULES for finding in rule(recipe, lists)]
