"""assemble-deck/1: a deck from image sets, written and packed as a .tarotdeck

See docs/RECIPE.md §5.2.

Messages name an entry by its kind and key, never by a file: a builder's file names can name the
work.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final, Literal

from lxx.archive import DECK_MIMETYPE, stored_size, stored_zip
from lxx.decks import provenance
from lxx.decks.cut import apply
from lxx.decks.find import check_present, pixels_of
from lxx.images.decode import RGBA
from lxx.images.scale import encode_png, encode_webp, scale
from lxx.inputs.directory import resolve, root
from lxx.inputs.index import Index, first_with
from lxx.inputs.store import cache_dir
from lxx.recipes import package
from lxx.recipes.build import (
    AssembleDeck,
    AssemblePack,
    Encoding,
    Hatch,
    PngEncoding,
    WebpEncoding,
)
from lxx.recipes.cards import ExactEntry
from lxx.recipes.inputs import BuildLocal, Fetched
from lxx.recipes.load import Loaded
from lxx.recipes.manifest import Recipe

MANIFEST: Final = "deck.toml"
MIMETYPE_ENTRY: Final = "mimetype"
_CHUNK: Final = 1 << 20

type Phase = Literal["indexing", "writing", "packing"]


@dataclass(frozen=True, slots=True)
class Step:
    """How far a build has got

    `indexing` counts files read, `writing` images written, and `packing` the container's
    bytes: writing it fills the first half, and hashing it the second.
    `label` names the entry just written, by kind and key, and is empty otherwise. No step
    names a file.
    """

    phase: Phase
    done: int
    total: int
    label: str = ""


type Progress = Callable[[Step], None]


class BuildError(Exception):
    """A recipe this lxx can't build as asked, or a build that doesn't match [expect]"""


class UnknownInput(BuildError):
    """A given input that isn't one of the recipe's build-local image inputs"""


@dataclass(frozen=True, slots=True)
class Built:
    slug: str
    deck: Path
    container: Path
    provenance: Path
    sha256: str
    cards: int
    backs: int
    heights: tuple[int, ...]
    warnings: tuple[str, ...]


def _quiet(step: Step) -> None:
    pass


def deck_method(recipe: Recipe) -> AssembleDeck:
    """The recipe's build, if it's one this lxx builds"""
    match recipe.build:
        case AssembleDeck() as build:
            return build
        case AssemblePack(method=method):
            raise BuildError(f"this lxx doesn't build {method} yet")
        case Hatch():
            raise BuildError("this lxx doesn't run a build hatch yet")


def image_inputs(recipe: Recipe) -> list[str]:
    """The names of the build-local inputs the image sets read, which `inputs` may place"""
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
    index: Index | None = None,
    jobs: int = 1,
    input_dir: Path | None = None,
) -> Built:
    """Build the recipe into `out` as `<slug>/`, `<slug>.tarotdeck` and `<slug>.provenance.toml`

    A build-local input's images are found under its path in `inputs`, else under `input_dir`,
    else under $LXX_INPUT_DIR. Entries are decoded, cut, scaled and encoded in `jobs` processes.
    The build is staged under lxx's cache directory, on a local disk, and moved into `out` once
    `[expect]` passes. A failure anywhere leaves `out`'s earlier outputs as they were.
    """
    if index is None:
        with Index.open() as opened:
            return build_deck(loaded, out, inputs, progress, opened, jobs, input_dir)

    recipe, given = loaded.recipe, dict(inputs or {})
    method = deck_method(recipe)
    _check_out(loaded.directory, out)
    directories = _directories(recipe, given, input_dir)
    _check_files(method)

    def indexing(done: int, total: int) -> None:
        progress(Step("indexing", done, total))

    for image_set in method.images:
        cards = loaded.cards[image_set.input]
        check_present(cards, directories[image_set.input], index, jobs=jobs, progress=indexing)

    recipe_sha256 = package.sha256(loaded.directory)
    slug = recipe.recipe.slug
    out.mkdir(parents=True, exist_ok=True)
    (cache := cache_dir() / "build").mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="lxx-build-", dir=cache))
    try:
        deck = staging / slug
        records = _write_deck(loaded, method, directories, deck, index, progress, jobs)

        container = staging / f"{slug}.tarotdeck"
        sha256 = _pack(_container_entries(deck), container, progress)

        cards = sum(len(loaded.cards[s.input].card) for s in method.images)
        backs = sum(len(loaded.cards[s.input].back) for s in method.images)
        warnings = _check_expect(recipe, sha256, cards, backs)

        record = staging / f"{slug}.provenance.toml"
        record.write_bytes(provenance.render(recipe, method, recipe_sha256, sha256, records))

        finals = _publish((deck, container, record), out)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return Built(
        slug=slug,
        deck=finals[0],
        container=finals[1],
        provenance=finals[2],
        sha256=sha256,
        cards=cards,
        backs=backs,
        heights=tuple(method.deck.heights),
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Before anything is read
# ---------------------------------------------------------------------------


def _check_out(recipe: Path, out: Path) -> None:
    # A build written into the recipe would become part of its package
    try:
        inside = out.resolve().relative_to(recipe.resolve())
    except ValueError:
        return
    if not any(part.startswith(".") for part in inside.parts):
        raise BuildError(
            "the output directory is inside the recipe, whose package would then hold the"
            " build; choose one outside it"
        )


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


# ---------------------------------------------------------------------------
# Writing the deck
# ---------------------------------------------------------------------------


def _write_deck(
    loaded: Loaded,
    method: AssembleDeck,
    directories: Mapping[str, Path],
    deck: Path,
    index: Index,
    progress: Progress,
    jobs: int,
) -> list[provenance.Record]:
    deck.mkdir()
    shutil.copyfile(loaded.directory / method.deck.manifest, deck / MANIFEST)
    for path in method.deck.files:
        target = deck / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(loaded.directory / path, target)

    heights = tuple(method.deck.heights)
    work: list[_Job] = []
    records: list[provenance.Record] = []
    for image_set in method.images:
        directory = directories[image_set.input]
        for entry in loaded.cards[image_set.input].entries():
            candidates = tuple(index.candidates(entry.pixels, directory))
            work.append(_Job(entry, directory, candidates, heights, method.deck.encoding, deck))
            records.append(provenance.Record(image_set.input, image_set.binding, entry))

    total, done = len(work) * len(heights), 0
    progress(Step("writing", done, total))
    for job, result in as_finished(_render, work, jobs):
        index.forget(list(result.paths))
        if not result.written:
            # Changed since it was indexed: find it again, rescanning once
            _write_entry(pixels_of(job.entry, job.directory, index), job)
        done += len(heights)
        progress(Step("writing", done, total, job.entry.label))
    return records


@dataclass(frozen=True, slots=True)
class _Job:
    """One entry to write at every height. It crosses to a worker process."""

    entry: ExactEntry
    directory: Path
    """Where the entry is found again if its candidates are stale"""
    candidates: tuple[str, ...]
    heights: tuple[int, ...]
    encoding: Encoding
    deck: Path


@dataclass(frozen=True, slots=True)
class _Done:
    written: bool
    """False if no candidate had the entry's pixels"""
    paths: tuple[str, ...]
    """Candidates whose pixels didn't match, for the index to forget"""


def _render(job: _Job) -> _Done:
    """A worker's part: find the entry's pixels among its candidates and write it"""
    rgba, stale = first_with(job.entry.pixels, job.candidates)
    if rgba is not None:
        _write_entry(rgba, job)
    return _Done(rgba is not None, tuple(stale))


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


def _write_entry(rgba: RGBA, job: _Job) -> None:
    entry = job.entry
    cut = apply(rgba, entry)
    if (tallest := max(job.heights)) > cut.shape[0]:
        raise BuildError(
            f"{entry.label}: h{tallest} is taller than its cut image"
            f" ({cut.shape[0]}px), and lxx doesn't upscale"
        )
    for height in job.heights:
        target = job.deck / f"h{height}" / f"{entry.asset_path}.{job.encoding.format}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_encode(scale(cut, height), job.encoding))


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
    total = stored_size(sizes)

    progress(Step("packing", 0, total))
    with container.open("wb") as file:
        stored_zip(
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


def _check_expect(recipe: Recipe, sha256: str, cards: int, backs: int) -> tuple[str, ...]:
    """Fail on a mismatch. Return the warnings: a missing sha256."""
    expect = recipe.expect
    counts = expect.counts if expect is not None else {}
    problems = [
        f"[expect].{key} is {counts[key]}, and the build has {actual}"
        for key, actual in (("cards", cards), ("backs", backs))
        if key in counts and counts[key] != actual
    ]
    if expect is not None and expect.sha256 is not None and expect.sha256 != sha256:
        problems.append(f"[expect].sha256 is {expect.sha256}, and the build is {sha256}")
    if problems:
        raise BuildError("\n".join(problems))

    if expect is None or expect.sha256 is None:
        return (f"no [expect].sha256; the build is {sha256}",)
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
