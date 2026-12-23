"""Build a deck"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from lxx.decks import provenance
from lxx.decks.container import write_container
from lxx.decks.content import ContentDigest, deck_content_digest
from lxx.decks.errors import BuildError
from lxx.decks.find import require_cards
from lxx.decks.output import publish_outputs, staging_dir
from lxx.decks.plan import DeckPlan, plan_deck
from lxx.decks.progress import Progress, Step
from lxx.decks.write import WrittenDeck, write_deck
from lxx.hashes import FileSha256
from lxx.inputs.index import PixelIndex
from lxx.recipes import package
from lxx.recipes.encoding import Encoding
from lxx.recipes.load import LoadedRecipe
from lxx.recipes.manifest import Recipe


@dataclass(frozen=True, slots=True)
class Built:
    slug: str
    deck: Path
    container: Path
    provenance: Path
    sha256: FileSha256
    content: ContentDigest
    encoding: Encoding
    cards: int
    backs: int
    heights: tuple[int, ...]
    warnings: tuple[str, ...]


def _quiet(step: Step) -> None:
    pass


def build_deck(
    loaded: LoadedRecipe,
    out: Path,
    inputs: Mapping[str, Path] | None = None,
    progress: Progress = _quiet,
    jobs: int = 1,
    input_dir: Path | None = None,
    encoding: Encoding | None = None,
) -> Built:
    """Build the recipe into an output dir"""
    plan = plan_deck(loaded, out, inputs, input_dir, encoding)
    slug = plan.slug

    with staging_dir() as staging:
        deck = staging / slug
        with PixelIndex.open() as index:
            _require_images(plan, index, progress, jobs)
            recipe_sha256 = package.sha256(loaded.directory)
            out.mkdir(parents=True, exist_ok=True)
            written = write_deck(plan, deck, index, progress, jobs)

        content = deck_content_digest(written.files, written.images())
        warnings = _check_expect(loaded.recipe, content, plan.cards, plan.backs)

        container = staging / f"{slug}.tarotdeck"
        sha256 = write_container(deck, container, progress)

        record = staging / f"{loaded.recipe.recipe.slug}.provenance.toml"
        _write_provenance(
            record,
            plan=plan,
            written=written,
            recipe_sha256=recipe_sha256,
            content=content,
            sha256=sha256,
        )

        finals = publish_outputs((deck, container, record), out)

    return Built(
        slug=slug,
        deck=finals[0],
        container=finals[1],
        provenance=finals[2],
        sha256=sha256,
        content=content,
        encoding=plan.encoding,
        cards=plan.cards,
        backs=plan.backs,
        heights=tuple(plan.method.deck.heights),
        warnings=warnings,
    )


def _require_images(plan: DeckPlan, index: PixelIndex, progress: Progress, jobs: int) -> None:
    """Fail, naming every entry, unless each image set's input has all its images"""

    def indexing(done: int, total: int) -> None:
        progress(Step("indexing", done, total))

    for image_set in plan.method.images:
        cards = plan.loaded.cards[image_set.input]
        directory = plan.directories[image_set.input]
        require_cards(cards, directory, index, jobs=jobs, progress=indexing)


def _write_provenance(
    record: Path,
    *,
    plan: DeckPlan,
    written: WrittenDeck,
    recipe_sha256: FileSha256,
    content: ContentDigest,
    sha256: FileSha256,
) -> None:
    record.write_bytes(
        provenance.render(
            plan.loaded.recipe,
            plan.method,
            plan.encoding,
            recipe_sha256,
            provenance.Output(content=content, sha256=sha256),
            written.records,
        )
    )


def _check_expect(
    recipe: Recipe, content: ContentDigest, cards: int, backs: int
) -> tuple[str, ...]:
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
