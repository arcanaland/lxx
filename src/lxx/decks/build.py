"""Build a deck"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final, Literal

from lxx.archive import DECK_MIMETYPE, write_zip, zip_size
from lxx.decks import provenance
from lxx.decks.content import deck_content_digest, has_unhashable_character, image_path
from lxx.decks.cut import apply
from lxx.decks.find import find_card, require_cards
from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA
from lxx.images.hashes import PixelHash
from lxx.images.scale import encode_png, encode_webp, scale
from lxx.inputs.directory import resolve, root
from lxx.inputs.index import PixelIndex, first_with
from lxx.inputs.store import cache_dir
from lxx.recipes import package
from lxx.recipes.build import AssembleDeck, AssemblePack, Hatch
from lxx.recipes.cards import ExactEntry
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.inputs import BuildLocal, Fetched
from lxx.recipes.load import Loaded
from lxx.recipes.manifest import Recipe

MANIFEST: Final = "deck.toml"
MIMETYPE_ENTRY: Final = "mimetype"
_CHUNK: Final = 1 << 20

type Phase = Literal["indexing", "writing", "packing"]


@dataclass(frozen=True, slots=True)
class Step:
    """How far a build has progressed"""

    phase: Phase
    done: int
    total: int
    label: str = ""


type Progress = Callable[[Step], None]


class BuildError(Exception):
    """Cannot build this recipe"""


class UnknownInput(BuildError):
    """A given input that isn't one of the recipe's build-local image inputs"""


@dataclass(frozen=True, slots=True)
class Built:
    slug: str
    deck: Path
    container: Path
    provenance: Path
    sha256: str
    """The package file's hash: a record of this build, which another encoder may not repeat"""
    content: str
    """The deck's lxx-deck-content/1 digest, which [expect].content checks"""
    encoding: Encoding
    """The encoding the images were written in"""
    cards: int
    backs: int
    heights: tuple[int, ...]
    warnings: tuple[str, ...]


def _quiet(step: Step) -> None:
    pass


def deck_method(recipe: Recipe) -> AssembleDeck:
    """The recipe's build"""
    match recipe.build:
        case AssembleDeck() as build:
            return build
        case AssemblePack(method=method):
            raise BuildError(f"this lxx doesn't build {method} yet")
        case Hatch():
            raise BuildError("this lxx doesn't run a build hatch yet")


DEFAULT_ENCODING: Final = PngEncoding(format="png")
"""Every reader of a deck handles PNG"""


def deck_encoding(method: AssembleDeck, override: Encoding | None = None) -> Encoding:
    """The encoding a build writes: the builder's override, else the recipe's, else PNG"""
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


def build_deck(
    loaded: Loaded,
    out: Path,
    inputs: Mapping[str, Path] | None = None,
    progress: Progress = _quiet,
    index: PixelIndex | None = None,
    jobs: int = 1,
    input_dir: Path | None = None,
    encoding: Encoding | None = None,
) -> Built:
    """Build the recipe into an output dir

    `encoding` replaces the recipe's [build.deck.encoding]. It changes the package file, never
    the deck's content.
    """
    with nullcontext(index) if index is not None else PixelIndex.open() as pixel_index:
        recipe, given = loaded.recipe, dict(inputs or {})
        method = deck_method(recipe)
        encoding = deck_encoding(method, encoding)
        _check_out(loaded.directory, out)
        directories = _directories(recipe, given, input_dir)
        _check_files(method)
        _check_paths(loaded, method)

        def indexing(done: int, total: int) -> None:
            progress(Step("indexing", done, total))

        for image_set in method.images:
            cards = loaded.cards[image_set.input]
            require_cards(
                cards, directories[image_set.input], pixel_index, jobs=jobs, progress=indexing
            )

        recipe_sha256 = package.sha256(loaded.directory)
        slug = recipe.recipe.slug
        out.mkdir(parents=True, exist_ok=True)
        (cache := cache_dir() / "build").mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix="lxx-build-", dir=cache))
        try:
            deck = staging / slug
            written = _write_deck(
                loaded, method, encoding, directories, deck, pixel_index, progress, jobs
            )
            content = deck_content_digest(written.files, written.images())

            cards = sum(len(loaded.cards[s.input].card) for s in method.images)
            backs = sum(len(loaded.cards[s.input].back) for s in method.images)
            warnings = _check_expect(recipe, content, cards, backs)

            container = staging / f"{slug}.tarotdeck"
            sha256 = _pack(_container_entries(deck), container, progress)

            record = staging / f"{slug}.provenance.toml"
            record.write_bytes(
                provenance.render(
                    recipe,
                    method,
                    encoding,
                    recipe_sha256,
                    provenance.Output(content=content, sha256=sha256),
                    written.records,
                )
            )

            finals = _publish((deck, container, record), out)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        return Built(
            slug=slug,
            deck=finals[0],
            container=finals[1],
            provenance=finals[2],
            sha256=sha256,
            content=content,
            encoding=encoding,
            cards=cards,
            backs=backs,
            heights=tuple(method.deck.heights),
            warnings=warnings,
        )


# ---------------------------------------------------------------------------
# Before anything is read
# ---------------------------------------------------------------------------


def _check_out(recipe: Path, out: Path) -> None:
    try:
        inside = out.resolve().relative_to(recipe.resolve())
    except ValueError:
        return

    if not any(part.startswith(".") for part in inside.parts):
        raise BuildError("the output directory is inside the recipe")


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


def _check_files(method: AssembleDeck) -> None:
    roots = {f"h{height}" for height in method.deck.heights}
    seen: set[str] = set()
    for path in method.deck.files:
        first = PurePosixPath(path).parts[0]
        if path in (MANIFEST, MIMETYPE_ENTRY) or first in roots:
            raise BuildError(
                f"[build.deck].files: {path} would overwrite a file the build writes"
            )
        if path in seen:
            raise BuildError(f"[build.deck].files: {path} is listed twice")

        seen.add(path)


def _check_paths(loaded: Loaded, method: AssembleDeck) -> None:
    """Every path the content digest will hold fits on its line"""
    for i, path in enumerate(method.deck.files):
        if has_unhashable_character(path):
            raise BuildError(
                f"[build.deck].files[{i}]: a path in a deck can't hold a space or a line feed"
            )
    for image_set in method.images:
        for entry in loaded.cards[image_set.input].entries():
            if has_unhashable_character(entry.asset_path):
                raise BuildError(f"{entry.label}: its asset path holds a space or a line feed")


# ---------------------------------------------------------------------------
# Writing the deck
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Written:
    """What the content digest and the provenance need from a written deck"""

    files: list[tuple[str, str]]
    """Each copied file's path in the deck and sha256"""
    records: list[provenance.Record]

    def images(self) -> Iterator[tuple[str, str]]:
        for record in self.records:
            for height, pixels in record.pixels_out:
                yield image_path(height, record.entry.asset_path), pixels


def _copy_hashed(source: Path, target: Path) -> str:
    """Copy a file, returning the sha256 of the bytes it wrote"""
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reading, target.open("wb") as writing:
        while chunk := reading.read(_CHUNK):
            digest.update(chunk)
            writing.write(chunk)
    return digest.hexdigest()


def _write_deck(
    loaded: Loaded,
    method: AssembleDeck,
    encoding: Encoding,
    directories: Mapping[str, Path],
    deck: Path,
    index: PixelIndex,
    progress: Progress,
    jobs: int,
) -> _Written:
    deck.mkdir()
    files = [(MANIFEST, _copy_hashed(loaded.directory / method.deck.manifest, deck / MANIFEST))]
    for path in method.deck.files:
        files.append((path, _copy_hashed(loaded.directory / path, deck / path)))

    heights = tuple(method.deck.heights)
    work: list[tuple[str, str, _Job]] = []

    for image_set in method.images:
        directory = directories[image_set.input]
        for entry in loaded.cards[image_set.input].entries():
            candidates = tuple(index.candidates(entry.pixels, directory))
            job = _Job(entry, directory, candidates, heights, encoding, deck)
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
    return _Written(files, records)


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


def _container_entries(deck: Path) -> Iterator[tuple[str, Path | bytes]]:
    """`mimetype` first, then every file of the deck by the UTF-8 bytes of its name"""
    yield MIMETYPE_ENTRY, DECK_MIMETYPE.encode("ascii")
    names = sorted(
        (path.relative_to(deck).as_posix() for path in deck.rglob("*") if path.is_file()),
        key=str.encode,
    )
    for name in names:
        yield name, deck / name


def _pack(
    entries: Iterator[tuple[str, Path | bytes]], container: Path, progress: Progress
) -> str:
    """Write the container and return its sha256, as one phase

    Writing and hashing can't share a pass: the zip writer goes back to fill in each entry's
    header once its CRC is known.
    """
    listed = list(entries)
    sizes = [(n, len(s) if isinstance(s, bytes) else s.stat().st_size) for n, s in listed]
    content = sum(size for _, size in sizes)
    total = zip_size(sizes)

    progress(Step("packing", 0, total))
    with container.open("wb") as file:
        write_zip(
            listed,
            file,
            lambda written: progress(Step("packing", total * written // (2 * content), total)),
        )

    digest = hashlib.sha256()
    size, hashed = container.stat().st_size, 0
    with container.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
            hashed += len(chunk)
            progress(Step("packing", total * (size + hashed) // (2 * size), total))
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# [expect]
# ---------------------------------------------------------------------------


def _check_expect(recipe: Recipe, content: str, cards: int, backs: int) -> tuple[str, ...]:
    """Fail on a mismatch. Return the warnings: a missing content digest."""
    expect = recipe.expect
    counts = expect.counts if expect is not None else {}
    problems = [
        f"[expect].{key} is {counts[key]}, and the build has {actual}"
        for key, actual in (("cards", cards), ("backs", backs))
        if key in counts and counts[key] != actual
    ]
    # The recipe's rules refuse [expect].sha256 on a deck: its file depends on the encoder
    if expect is not None and expect.content is not None and expect.content != content:
        problems.append(f"[expect].content is {expect.content}, and the build is {content}")
    if problems:
        raise BuildError("\n".join(problems))

    if expect is None or expect.content is None:
        return (f"no [expect].content; the build is {content}",)
    return ()


def _publish(built: tuple[Path, ...], out: Path) -> list[Path]:
    """Move the outputs into `out`, all of them before any earlier one is replaced

    Across filesystems a move is a copy, which can fail partway: `out`'s earlier outputs are
    untouched until every new one is there.
    """
    landing = Path(tempfile.mkdtemp(prefix=".lxx-build-", dir=out))
    try:
        for path in built:
            shutil.move(path, landing / path.name)
        finals = [out / path.name for path in built]
        for final in finals:
            _replace(landing / final.name, final)
        return finals
    finally:
        shutil.rmtree(landing, ignore_errors=True)


def _replace(built: Path, final: Path) -> None:
    if final.is_dir() and not final.is_symlink():
        shutil.rmtree(final)
    elif final.exists() or final.is_symlink():
        final.unlink()
    os.replace(built, final)
