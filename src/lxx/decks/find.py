"""Finding a card list's entries in an input"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxx.images.decode import RGBA
from lxx.inputs.directory import InputError
from lxx.inputs.index import Counter, Index
from lxx.recipes.cards import CardList, ExactEntry


class CardNotFound(InputError):
    """An entry that doesn't match any image."""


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
        raise _not_found(missing)
    return [Found(entry, found[i]) for i, entry in enumerate(entries)]


def _uncounted(done: int, total: int) -> None:
    pass


def check_present(
    cards: CardList,
    directory: Path,
    index: Index,
    *,
    jobs: int = 1,
    progress: Counter = _uncounted,
) -> None:
    """Fail, naming every entry, unless each has an indexed image under `directory`

    Nothing is decoded, so a whole deck is checked before any of it is built. If any entry isn't
    in the index, the directory is rescanned, once, in `jobs` processes, and looked up again.
    """
    missing = [entry for entry in cards.entries() if not index.has(entry.pixels, directory)]
    if missing:
        index.refresh(directory, jobs=jobs, progress=progress)
        missing = [entry for entry in missing if not index.has(entry.pixels, directory)]
    if missing:
        raise _not_found(missing)


def pixels_of(entry: ExactEntry, directory: Path, index: Index) -> RGBA:
    """One entry's pixels, decoded and checked against its hash

    A file that changed since it was indexed is found again after one rescan.
    """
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
