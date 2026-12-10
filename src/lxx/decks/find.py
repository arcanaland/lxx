"""Finding a card list's entries in an input"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxx.images.decode import RGBA
from lxx.inputs.directory import InputError
from lxx.inputs.index import Counter, PixelIndex
from lxx.recipes.cards import CardList, ExactEntry


class CardNotFound(InputError):
    """An entry that doesn't match any image."""


@dataclass(frozen=True, slots=True)
class Found:
    entry: ExactEntry
    """The card or back, with its card list's defaults applied"""
    rgba: RGBA = field(repr=False)


def find_cards(cards: CardList, directory: Path, index: PixelIndex) -> list[Found]:
    """Find cards from a card list in a given dir"""
    require_cards(cards, directory, index)
    return [Found(entry, find_card(entry, directory, index)) for entry in cards.entries()]


def _uncounted(done: int, total: int) -> None:
    pass


def require_cards(
    cards: CardList,
    directory: Path,
    index: PixelIndex,
    *,
    jobs: int = 1,
    progress: Counter = _uncounted,
) -> None:
    """Verify that every card in a card list exists in the index"""
    if missing := _unindexed(cards.entries(), directory, index):
        index.refresh(directory, jobs=jobs, progress=progress)
        if missing := _unindexed(missing, directory, index):
            raise _not_found(missing)


def _unindexed(
    entries: list[ExactEntry], directory: Path, index: PixelIndex
) -> list[ExactEntry]:
    return [entry for entry in entries if not index.has(entry.pixels, directory)]


def find_card(entry: ExactEntry, directory: Path, index: PixelIndex) -> RGBA:
    """One entry's pixels decoded and checked against its hash"""
    rgba = index.lookup(entry.pixels, directory)

    if rgba is None:
        index.refresh(directory)
        rgba = index.lookup(entry.pixels, directory)

    if rgba is None:
        raise _not_found([entry])

    return rgba


def _not_found(missing: list[ExactEntry]) -> CardNotFound:
    return CardNotFound(
        "\n".join(
            f"{entry.label}: no image in the input directory has pixels {entry.pixels}"
            for entry in missing
        )
    )
