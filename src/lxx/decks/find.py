"""Finding a card list's entries in an input (docs/RECIPE.md §4.3)"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxx.images.decode import RGBA
from lxx.inputs.index import Index, InputError
from lxx.recipes.cards import CardList, ExactEntry


class CardNotFound(InputError):
    """An entry no image has. The message names the entry and its hash, never a file."""


@dataclass(frozen=True, slots=True)
class Found:
    entry: ExactEntry
    """The card or back, with its card list's defaults applied"""
    rgba: RGBA = field(repr=False)


def find_cards(cards: CardList, directory: Path, index: Index | None = None) -> list[Found]:
    """Each entry's pixels, found under `directory` by its hash, in the card list's order

    If any entry isn't in the index, the directory is rescanned, once, and looked up again.
    """
    if index is None:
        with Index.open() as opened:
            return find_cards(cards, directory, opened)
    entries = cards.entries()
    found: dict[int, RGBA] = {}
    for rescanned in (False, True):
        for i, entry in enumerate(entries):
            if i not in found and (rgba := index.lookup(entry.pixels, directory)) is not None:
                found[i] = rgba
        if len(found) == len(entries) or rescanned:
            break
        index.refresh(directory)
    missing = [entry for i, entry in enumerate(entries) if i not in found]
    if missing:
        raise CardNotFound(
            "\n".join(
                f"{entry.label}: no image in the input directory has pixels {entry.pixels}"
                for entry in missing
            )
        )
    return [Found(entry, found[i]) for i, entry in enumerate(entries)]
