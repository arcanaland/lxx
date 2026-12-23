"""The build plan for a deck"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lxx.decks.content import has_unhashable_character
from lxx.decks.errors import BuildError, UnknownInput
from lxx.inputs.directory import resolve, root
from lxx.recipes.build import AssembleDeck, AssemblePack, Hatch
from lxx.recipes.encoding import Encoding, PngEncoding
from lxx.recipes.inputs import BuildLocal, Fetched
from lxx.recipes.load import LoadedRecipe
from lxx.recipes.manifest import Recipe
from lxx.recipes.package import lands_in_recipe
from lxx.recipes.toml import OUTPUT_DIR

DEFAULT_ENCODING: Final = PngEncoding(format="png")


@dataclass(frozen=True, slots=True)
class DeckPlan:
    """The build plan for a deck"""

    loaded: LoadedRecipe
    method: AssembleDeck
    encoding: Encoding
    directories: Mapping[str, Path]
    """Where each image set's input is found"""

    @property
    def slug(self) -> str:
        """The deck's own name, which its directory and package file take"""
        return self.loaded.recipe.output.slug

    @property
    def cards(self) -> int:
        return sum(len(self.loaded.cards[s.input].card) for s in self.method.images)

    @property
    def backs(self) -> int:
        return sum(len(self.loaded.cards[s.input].back) for s in self.method.images)


@dataclass(frozen=True, slots=True)
class DeckSummary:
    """What a deck build writes, read from its recipe before any input is checked"""

    entries: int
    heights: tuple[int, ...]
    encoding: Encoding


def summarize_deck(
    loaded: LoadedRecipe, encoding: Encoding | None = None
) -> DeckSummary | None:
    """What the recipe's deck build writes, or None if its build isn't a deck"""
    method = loaded.recipe.build
    if not isinstance(method, AssembleDeck):
        return None
    return DeckSummary(
        entries=sum(len(loaded.cards[s.input].entries()) for s in method.images),
        heights=tuple(method.deck.heights),
        encoding=deck_encoding(method, encoding),
    )


def plan_deck(
    loaded: LoadedRecipe,
    out: Path,
    inputs: Mapping[str, Path] | None = None,
    input_dir: Path | None = None,
    encoding: Encoding | None = None,
) -> DeckPlan:
    """Verify a deck recipe and construct a plan"""
    recipe = loaded.recipe
    method = deck_method(recipe)
    encoding = deck_encoding(method, encoding)

    _check_out_dir(loaded.directory, out)

    directories = _directories(recipe, dict(inputs or {}), input_dir)
    _check_paths(loaded, method)

    return DeckPlan(loaded, method, encoding, directories)


def deck_method(recipe: Recipe) -> AssembleDeck:
    """The recipe's build"""
    match recipe.build:
        case AssembleDeck() as build:
            return build
        case AssemblePack(method=method):
            raise BuildError(f"this lxx doesn't build {method} yet")
        case Hatch():
            raise BuildError("this lxx doesn't run a build hatch yet")


def deck_encoding(method: AssembleDeck, override: Encoding | None = None) -> Encoding:
    """The encoding a build writes"""
    if override is not None:
        return override

    if method.deck.encoding is not None:
        return method.deck.encoding

    return DEFAULT_ENCODING


def image_inputs(recipe: Recipe) -> list[str]:
    """The names of the build-local inputs"""
    return [
        image_set.input
        for image_set in recipe.image_sets()
        if isinstance(recipe.named(image_set.input), BuildLocal)
    ]


def _check_out_dir(recipe: Path, out: Path) -> None:
    if lands_in_recipe(recipe, out):
        better = recipe / OUTPUT_DIR
        raise BuildError(f"that would put the build inside the recipe. Try --out {better}")


def _directories(
    recipe: Recipe, given: dict[str, Path], input_dir: Path | None
) -> dict[str, Path]:
    """Where each image set's input is found"""
    local = image_inputs(recipe)
    for name in given:
        if name not in local:
            raise UnknownInput(f"--input {name}: not a build-local image input of this recipe")

    out: dict[str, Path] = {}
    for image_set in recipe.image_sets():
        name = image_set.input
        match recipe.named(name):
            case Fetched():
                raise BuildError(
                    f"input {name}: this lxx doesn't build fetched image inputs yet"
                )
            case BuildLocal():
                if name in given:
                    out[name] = resolve(given[name])
                else:
                    out[name] = resolve(input_dir if input_dir is not None else root())
            case _:
                # The recipe's rules refuse a vendored image input before a build starts
                raise BuildError(
                    f"input {name}: an image set reads a fetched or build-local input"
                )
    return out


def _check_paths(loaded: LoadedRecipe, method: AssembleDeck) -> None:
    """Every image's path fits on its line of the content digest"""
    for image_set in method.images:
        for entry in loaded.cards[image_set.input].entries():
            if has_unhashable_character(entry.asset_path):
                raise BuildError(f"{entry.label}: its asset path holds a space or a line feed")
