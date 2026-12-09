"""The lxx command

The terminal is this module's alone. stdout carries only results a script reads. Progress and
the summary go to stderr, and only when stderr is a terminal, so a CI log holds plain lines.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Final, TextIO

import cyclopts
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from lxx.decks.build import BuildError, Built, UnknownInput, build_deck
from lxx.decks.cut import TransformError
from lxx.inputs.directory import InputError
from lxx.recipes.load import load
from lxx.recipes.package import PackageError
from lxx.recipes.toml import RecipeError

OK: Final = 0
FAILED: Final = 1
USAGE: Final = 2

app = cyclopts.App(name="lxx", help="Build tarot decks and esoterica packs from recipes.")


def _pairs(type_: object, values: Sequence[str] | None) -> None:
    for value in values or ():
        name, equals, path = value.partition("=")
        if not (name and equals and path):
            raise ValueError("takes NAME=PATH")


@app.command
def build(
    recipe: Path = Path("."),
    /,
    *,
    input: Annotated[
        list[str] | None,
        cyclopts.Parameter(consume_multiple=False, negative=(), validator=_pairs),
    ] = None,
    out: Path = Path("dist"),
) -> int:
    """Build a recipe's deck.

    Parameters
    ----------
    recipe
        The recipe directory, holding arcana-build.toml.
    input
        NAME=PATH: find input NAME's images under PATH instead of $LXX_INPUT_DIR. Repeatable.
    out
        Where the deck, its .tarotdeck and its provenance are written.
    """
    inputs = {}
    for value in input or ():
        name, _, path = value.partition("=")
        inputs[name] = Path(path)
    return run(recipe, inputs, out, Console(stderr=True), sys.stdout)


def run(recipe: Path, inputs: dict[str, Path], out: Path, err: Console, stdout: TextIO) -> int:
    """`lxx build`, given its consoles"""

    def say(line: str) -> None:
        # A key path such as [build.deck] would be read as Rich markup
        err.print(line, markup=False, highlight=False, soft_wrap=True)

    try:
        loaded = load(recipe)
    except RecipeError as exc:
        for finding in exc.findings:
            say(str(finding))
        return FAILED

    progress = Progress(
        TextColumn("{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=err,
        disable=not err.is_terminal,
    )
    try:
        with progress:
            task = progress.add_task("finding images", total=None)

            def step(label: str, done: int, total: int) -> None:
                progress.update(task, description=label, completed=done, total=total)

            built = build_deck(loaded, out, inputs, step)
    except UnknownInput as exc:
        say(f"error: {exc}")
        return USAGE
    except (BuildError, InputError, TransformError, PackageError) as exc:
        for line in str(exc).splitlines():
            say(f"error: {line}")
        return FAILED

    for warning in built.warnings:
        say(f"warning: {warning}")
    if err.is_terminal:
        err.print(_summary(built))
    print(f"{built.sha256}  {built.container.name}", file=stdout)
    return OK


def _summary(built: Built) -> Table:
    table = Table(title=f"Built {built.slug}", show_header=False, title_justify="left")
    table.add_column(style="bold")
    table.add_column()
    table.add_row("cards", str(built.cards))
    table.add_row("backs", str(built.backs))
    table.add_row("heights", ", ".join(f"h{h}" for h in built.heights))
    table.add_row("sha256", built.sha256)
    for path in (built.container, built.deck, built.provenance):
        table.add_row("wrote", path.name)
    return table
