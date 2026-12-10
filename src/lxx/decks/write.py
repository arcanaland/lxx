"""Writing a deck's files and images into a directory"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lxx.decks import provenance
from lxx.decks.content import MANIFEST, image_path
from lxx.decks.cut import apply
from lxx.decks.errors import BuildError
from lxx.decks.find import find_card
from lxx.decks.plan import DeckPlan
from lxx.decks.progress import Progress, Step
from lxx.decks.provenance import PixelsOut
from lxx.hashes import FileSha256
from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA
from lxx.images.hashes import PixelHash
from lxx.images.scale import encode_png, encode_webp, scale
from lxx.inputs.index import PixelIndex, first_with
from lxx.recipes.cards import ExactEntry
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.workers import map_unordered

_CHUNK: Final = 1 << 20


@dataclass(frozen=True, slots=True)
class WrittenDeck:
    files: list[tuple[str, FileSha256]]
    records: list[provenance.Record]

    def images(self) -> Iterator[tuple[str, str]]:
        for record in self.records:
            for height, pixels in record.pixels_out:
                yield image_path(height, record.entry.asset_path), pixels


def write_deck(
    plan: DeckPlan, deck: Path, index: PixelIndex, progress: Progress, jobs: int
) -> WrittenDeck:
    """Write the deck's files and images into the output dir"""
    deck.mkdir()
    files = _copy_files(plan, deck)
    tasks = _entry_tasks(plan, deck, index)
    written = _write_entries(tasks, index, progress, jobs)
    records = [
        provenance.Record(task.input, task.binding, task.entry, written[task.entry.identity])
        for task in tasks
    ]

    return WrittenDeck(files, records)


def _copy_files(plan: DeckPlan, deck: Path) -> list[tuple[str, FileSha256]]:
    """Copy the manifest and the recipe's other files into the deck, hashing each"""
    recipe, files = plan.loaded.directory, plan.method.deck.files
    out = [(MANIFEST, _copy_hashed(recipe / plan.method.deck.manifest, deck / MANIFEST))]
    out.extend((path, _copy_hashed(recipe / path, deck / path)) for path in files)
    return out


def _copy_hashed(source: Path, target: Path) -> FileSha256:
    """Copy a file returning its hash"""
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)

    with source.open("rb") as reading, target.open("wb") as writing:
        while chunk := reading.read(_CHUNK):
            digest.update(chunk)
            writing.write(chunk)

    return FileSha256(digest.hexdigest())


@dataclass(frozen=True, slots=True)
class _EntryTask:
    """One entry to write at every height, in a worker process"""

    input: str
    binding: str
    entry: ExactEntry
    directory: Path
    """Where the entry is found again if its candidates are stale"""
    candidates: tuple[str, ...]
    """The indexed files that had the entry's pixels, as the index last saw them"""
    heights: tuple[int, ...]
    encoding: Encoding
    deck: Path


@dataclass(frozen=True, slots=True)
class _TaskResult:
    pixels_out: PixelsOut | None
    """None if no candidate had the entry's pixels"""
    stale: tuple[str, ...]
    """Candidates whose pixels didn't match, for the index to forget"""


def _entry_tasks(plan: DeckPlan, deck: Path, index: PixelIndex) -> list[_EntryTask]:
    """A task for every entry of every image set, in the card lists' order"""
    heights = tuple(plan.method.deck.heights)
    tasks: list[_EntryTask] = []
    for image_set in plan.method.images:
        directory = plan.directories[image_set.input]
        for entry in plan.loaded.cards[image_set.input].entries():
            candidates = tuple(index.candidates(entry.pixels, directory))
            tasks.append(
                _EntryTask(
                    image_set.input,
                    image_set.binding,
                    entry,
                    directory,
                    candidates,
                    heights,
                    plan.encoding,
                    deck,
                )
            )
    return tasks


def _write_entries(
    tasks: list[_EntryTask], index: PixelIndex, progress: Progress, jobs: int
) -> dict[tuple[str, str], PixelsOut]:
    """Write every entry"""
    total = sum(len(task.heights) for task in tasks)
    done = 0
    progress(Step("writing", done, total))

    out: dict[tuple[str, str], PixelsOut] = {}
    for task, result in map_unordered(_write_from_candidates, tasks, jobs):
        index.forget(list(result.stale))
        if result.pixels_out is None:
            out[task.entry.identity] = _write_after_rescan(task, index)
        else:
            out[task.entry.identity] = result.pixels_out
        done += len(task.heights)
        progress(Step("writing", done, total, task.entry.label))

    return out


def _write_from_candidates(task: _EntryTask) -> _TaskResult:
    """A worker's part: find the entry's pixels among its candidates and write it"""
    rgba, stale = first_with(task.entry.pixels, task.candidates)
    pixels_out = _write_entry(rgba, task) if rgba is not None else None
    return _TaskResult(pixels_out, tuple(stale))


def _write_after_rescan(task: _EntryTask, index: PixelIndex) -> PixelsOut:
    """Write an entry whose file changed since it was indexed, finding it again"""
    return _write_entry(find_card(task.entry, task.directory, index), task)


def _write_entry(rgba: RGBA, task: _EntryTask) -> PixelsOut:
    """Write the entry at every height"""
    entry = task.entry
    cut = apply(rgba, entry)

    if (tallest := max(task.heights)) > cut.shape[0]:
        raise BuildError(
            f"{entry.label}: h{tallest} is taller than its cut image"
            f" ({cut.shape[0]}px), and lxx doesn't upscale"
        )

    out: list[tuple[int, PixelHash]] = []

    for height in task.heights:
        target = task.deck / f"h{height}" / f"{entry.asset_path}.{task.encoding.format}"
        target.parent.mkdir(parents=True, exist_ok=True)
        scaled = scale(cut, height)
        out.append((height, pixel_hash(scaled)))
        target.write_bytes(_encode(scaled, task.encoding))

    return tuple(out)


def _encode(rgba: RGBA, encoding: Encoding) -> bytes:
    match encoding:
        case PngEncoding():
            return encode_png(rgba, encoding.level)
        case WebpEncoding():
            return encode_webp(
                rgba,
                lossless=encoding.lossless,
                quality=encoding.quality,
                method=encoding.method,
            )
