"""Writing a deck's files and images into a directory"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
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
from lxx.hashes import FileSha256
from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA
from lxx.images.hashes import PixelHash
from lxx.images.scale import encode_png, encode_webp, scale
from lxx.inputs.index import PixelIndex, first_with
from lxx.recipes.cards import ExactEntry
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding

_CHUNK: Final = 1 << 20


@dataclass(frozen=True, slots=True)
class WrittenDeck:
    """What the content digest and the provenance need from a written deck"""

    files: list[tuple[str, FileSha256]]
    """Each copied file's path in the deck and sha256"""
    records: list[provenance.Record]

    def images(self) -> Iterator[tuple[str, str]]:
        for record in self.records:
            for height, pixels in record.pixels_out:
                yield image_path(height, record.entry.asset_path), pixels


def write_deck(
    plan: DeckPlan, deck: Path, index: PixelIndex, progress: Progress, jobs: int
) -> WrittenDeck:
    """Write the deck's files, and every entry at every height, into `deck`"""
    loaded, method = plan.loaded, plan.method
    deck.mkdir()
    files = [(MANIFEST, _copy_hashed(loaded.directory / method.deck.manifest, deck / MANIFEST))]
    for path in method.deck.files:
        files.append((path, _copy_hashed(loaded.directory / path, deck / path)))

    heights = tuple(method.deck.heights)
    work: list[tuple[str, str, _Job]] = []

    for image_set in method.images:
        directory = plan.directories[image_set.input]
        for entry in loaded.cards[image_set.input].entries():
            candidates = tuple(index.candidates(entry.pixels, directory))
            job = _Job(entry, directory, candidates, heights, plan.encoding, deck)
            work.append((image_set.input, image_set.binding, job))

    total, done = len(work) * len(heights), 0
    progress(Step("writing", done, total))

    out: dict[tuple[str, str], tuple[tuple[int, PixelHash], ...]] = {}
    for job, result in as_finished(_render, [job for _, _, job in work], jobs):
        index.forget(list(result.paths))
        pixels_out = result.pixels_out
        if pixels_out is None:
            # Changed since it was indexed: find it again, rescanning once
            pixels_out = _write_entry(find_card(job.entry, job.directory, index), job)
        out[job.entry.identity] = pixels_out
        done += len(heights)
        progress(Step("writing", done, total, job.entry.label))

    records = [
        provenance.Record(name, binding, job.entry, out[job.entry.identity])
        for name, binding, job in work
    ]
    return WrittenDeck(files, records)


def _copy_hashed(source: Path, target: Path) -> FileSha256:
    """Copy a file, returning the sha256 of the bytes it wrote"""
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reading, target.open("wb") as writing:
        while chunk := reading.read(_CHUNK):
            digest.update(chunk)
            writing.write(chunk)
    return FileSha256(digest.hexdigest())


@dataclass(frozen=True, slots=True)
class _Job:
    """One entry to write at every height."""

    entry: ExactEntry
    directory: Path
    """Where the entry is found again if its candidates are stale"""
    candidates: tuple[str, ...]
    heights: tuple[int, ...]
    encoding: Encoding
    deck: Path


@dataclass(frozen=True, slots=True)
class _Done:
    pixels_out: tuple[tuple[int, PixelHash], ...] | None
    """Each height and the pixel hash of what was encoded there. None if no candidate had the
    entry's pixels"""
    paths: tuple[str, ...]
    """Candidates whose pixels didn't match, for the index to forget"""


def _render(job: _Job) -> _Done:
    """A worker's part: find the entry's pixels among its candidates and write it"""
    rgba, stale = first_with(job.entry.pixels, job.candidates)
    pixels_out = _write_entry(rgba, job) if rgba is not None else None
    return _Done(pixels_out, tuple(stale))


def as_finished[T, R](
    function: Callable[[T], R], items: list[T], jobs: int
) -> Iterator[tuple[T, R]]:
    """Each item with `function`'s result, as each finishes, in `jobs` worker processes

    With one job, or one item, everything runs here, in order. The first failure is raised
    and every item not yet started is cancelled.
    """
    if jobs <= 1 or len(items) <= 1:
        for item in items:
            yield item, function(item)
        return

    with ProcessPoolExecutor(max_workers=min(jobs, len(items))) as pool:
        pending = {pool.submit(function, item): item for item in items}
        try:
            for future in as_completed(pending):
                yield pending.pop(future), future.result()
        finally:
            for future in pending:
                future.cancel()


def _write_entry(rgba: RGBA, job: _Job) -> tuple[tuple[int, PixelHash], ...]:
    """Write the entry at every height, returning each height's pixels before encoding"""
    entry = job.entry
    cut = apply(rgba, entry)
    if (tallest := max(job.heights)) > cut.shape[0]:
        raise BuildError(
            f"{entry.label}: h{tallest} is taller than its cut image"
            f" ({cut.shape[0]}px), and lxx doesn't upscale"
        )
    out: list[tuple[int, PixelHash]] = []
    for height in job.heights:
        target = job.deck / f"h{height}" / f"{entry.asset_path}.{job.encoding.format}"
        target.parent.mkdir(parents=True, exist_ok=True)
        scaled = scale(cut, height)
        out.append((height, pixel_hash(scaled)))
        target.write_bytes(_encode(scaled, job.encoding))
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
