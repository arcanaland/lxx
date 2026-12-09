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
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from lxx.archive import DECK_MIMETYPE, stored_zip
from lxx.decks import provenance
from lxx.decks.cut import apply
from lxx.decks.find import check_present, pixels_of
from lxx.images.scale import encode_png, scale
from lxx.inputs.directory import resolve, root
from lxx.inputs.index import Index
from lxx.recipes import package
from lxx.recipes.build import AssembleDeck, AssemblePack, Hatch
from lxx.recipes.inputs import BuildLocal, Fetched
from lxx.recipes.load import Loaded
from lxx.recipes.manifest import Recipe

MANIFEST: Final = "deck.toml"
MIMETYPE_ENTRY: Final = "mimetype"
_CHUNK: Final = 1 << 20

type Progress = Callable[[str, int, int], None]
"""Called after each step with its label, the steps done and the steps in all"""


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


def _quiet(label: str, done: int, total: int) -> None:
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
) -> Built:
    """Build the recipe into `out` as `<slug>/`, `<slug>.tarotdeck` and `<slug>.provenance.toml`

    Everything is built in a temporary directory inside `out` first. A failure anywhere leaves
    `out`'s earlier outputs as they were.
    """
    if index is None:
        with Index.open() as opened:
            return build_deck(loaded, out, inputs, progress, opened)

    recipe, given = loaded.recipe, dict(inputs or {})
    method = deck_method(recipe)
    _check_out(loaded.directory, out)
    directories = _directories(recipe, given)
    _check_files(method)

    for image_set in method.images:
        check_present(loaded.cards[image_set.input], directories[image_set.input], index)

    recipe_sha256 = package.sha256(loaded.directory)
    slug = recipe.recipe.slug
    out.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".lxx-build-", dir=out))
    try:
        deck = staging / slug
        records = _write_deck(loaded, method, directories, deck, index, progress)

        container = staging / f"{slug}.tarotdeck"
        with container.open("wb") as file:
            stored_zip(_container_entries(deck), file)
        sha256 = _sha256(container)

        cards = sum(len(loaded.cards[s.input].card) for s in method.images)
        backs = sum(len(loaded.cards[s.input].back) for s in method.images)
        warnings = _check_expect(recipe, sha256, cards, backs)

        record = staging / f"{slug}.provenance.toml"
        record.write_bytes(provenance.render(recipe, method, recipe_sha256, sha256, records))

        finals = [out / slug, out / container.name, out / record.name]
        for built, final in zip((deck, container, record), finals, strict=True):
            _replace(built, final)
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


def _directories(recipe: Recipe, given: dict[str, Path]) -> dict[str, Path]:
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
                out[name] = resolve(given[name] if name in given else root())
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
) -> list[provenance.Record]:
    deck.mkdir()
    shutil.copyfile(loaded.directory / method.deck.manifest, deck / MANIFEST)
    for path in method.deck.files:
        target = deck / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(loaded.directory / path, target)

    heights = method.deck.heights
    total = sum(len(loaded.cards[s.input].entries()) for s in method.images) * len(heights)
    done = 0
    records: list[provenance.Record] = []

    for image_set in method.images:
        directory = directories[image_set.input]
        for entry in loaded.cards[image_set.input].entries():
            cut = apply(pixels_of(entry, directory, index), entry)
            if (tallest := max(heights)) > cut.shape[0]:
                raise BuildError(
                    f"{entry.label}: h{tallest} is taller than its cut image"
                    f" ({cut.shape[0]}px), and lxx doesn't upscale"
                )
            for height in heights:
                data = encode_png(scale(cut, height))
                target = deck / f"h{height}" / f"{entry.asset_path}.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                done += 1
                progress(f"{entry.label} h{height}", done, total)
            records.append(provenance.Record(image_set.input, image_set.binding, entry))
    return records


def _container_entries(deck: Path) -> Iterator[tuple[str, Path | bytes]]:
    """`mimetype` first, then every file of the deck by the UTF-8 bytes of its name"""
    yield MIMETYPE_ENTRY, DECK_MIMETYPE.encode("ascii")
    names = sorted(
        (path.relative_to(deck).as_posix() for path in deck.rglob("*") if path.is_file()),
        key=str.encode,
    )
    for name in names:
        yield name, deck / name


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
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


def _replace(built: Path, final: Path) -> None:
    if final.is_dir() and not final.is_symlink():
        shutil.rmtree(final)
    elif final.exists() or final.is_symlink():
        final.unlink()
    os.replace(built, final)
