"""The lxx command

The terminal is this module's alone. stdout carries only results a script reads. Progress goes
to stderr: a live display on a terminal, and otherwise a plain line as each phase starts and
ends and every few seconds between, so a CI log shows a long build is alive.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated, Final, Self, TextIO

import cyclopts
from cyclopts.validators import Number
from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn, TimeElapsedColumn
from rich.table import Table

from lxx.decks.build import BuildError, Built, Phase, Step, UnknownInput, build_deck
from lxx.decks.cut import TransformError
from lxx.inputs.directory import InputError
from lxx.recipes.load import load
from lxx.recipes.package import PackageError
from lxx.recipes.toml import RecipeError

OK: Final = 0
FAILED: Final = 1
USAGE: Final = 2

HEARTBEAT: Final = 10.0
"""Seconds between plain progress lines within one phase"""

_MIB: Final = 1 << 20
_UNITS: Final[dict[Phase, str]] = {
    "indexing": "files",
    "writing": "images",
    "packing": "MiB",
    "hashing": "MiB",
}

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
    jobs: Annotated[int | None, cyclopts.Parameter(validator=Number(gte=1))] = None,
    quiet: Annotated[bool, cyclopts.Parameter(negative=())] = False,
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
    jobs
        Processes that index and encode images. Defaults to the CPUs available.
    quiet
        Print no progress and no summary: only the hash, warnings and errors.
    """
    inputs = {}
    for value in input or ():
        name, _, path = value.partition("=")
        inputs[name] = Path(path)
    workers = jobs if jobs is not None else os.process_cpu_count() or 1
    return run(recipe, inputs, out, Console(stderr=True), sys.stdout, jobs=workers, quiet=quiet)


def run(
    recipe: Path,
    inputs: dict[str, Path],
    out: Path,
    err: Console,
    stdout: TextIO,
    *,
    jobs: int = 1,
    quiet: bool = False,
    clock: Callable[[], float] = time.monotonic,
) -> int:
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

    reporter: _Live | _Plain | None = None
    if not quiet:
        reporter = _Live(err) if err.is_terminal else _Plain(say, clock)
    try:
        with reporter if reporter is not None else nullcontext():
            step = reporter.step if reporter is not None else _silent
            built = build_deck(loaded, out, inputs, step, jobs=jobs)
    except UnknownInput as exc:
        say(f"error: {exc}")
        return USAGE
    except (BuildError, InputError, TransformError, PackageError) as exc:
        for line in str(exc).splitlines():
            say(f"error: {line}")
        return FAILED

    for warning in built.warnings:
        say(f"warning: {warning}")
    if err.is_terminal and not quiet:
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


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------


def _silent(step: Step) -> None:
    pass


def _amount(phase: Phase, n: int) -> str:
    return f"{n / _MIB:.1f}" if _UNITS[phase] == "MiB" else str(n)


def _count(step: Step) -> str:
    done, total = _amount(step.phase, step.done), _amount(step.phase, step.total)
    return f"{done}/{total} {_UNITS[step.phase]}"


class _Live:
    """A terminal's display: a line per phase, each kept when it ends"""

    def __init__(self, console: Console) -> None:
        self._progress = Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.fields[count]}"),
            TimeElapsedColumn(),
            console=console,
        )
        self._task: TaskID | None = None
        self._phase: Phase | None = None
        self._ended = False

    def __enter__(self) -> Self:
        self._progress.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._progress.stop()

    def step(self, step: Step) -> None:
        if self._task is None or step.phase != self._phase or self._ended:
            self._task = self._progress.add_task(step.phase, count="")
            self._phase, self._ended = step.phase, False
        label = f"{step.phase} {step.label}" if step.label else step.phase
        self._progress.update(
            self._task,
            description=label,
            completed=step.done,
            total=step.total or None,
            count=_count(step),
            # An entry's label is shown as it's written, not only when the display next redraws
            refresh=bool(step.label),
        )
        if step.done >= step.total:
            self._progress.update(self._task, description=step.phase)
            self._progress.stop_task(self._task)
            self._ended = True


class _Plain:
    """Lines for a log: a phase's start and end, and its count every `HEARTBEAT` seconds"""

    def __init__(self, say: Callable[[str], None], clock: Callable[[], float]) -> None:
        self._say, self._clock = say, clock
        self._phase: Phase | None = None
        self._ended = True
        self._started = self._last = 0.0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def step(self, step: Step) -> None:
        now = self._clock()
        if step.phase != self._phase or self._ended:
            self._phase, self._ended = step.phase, False
            self._started = self._last = now
            self._say(f"{step.phase}: {_amount(step.phase, step.total)} {_UNITS[step.phase]}")
        elif now - self._last >= HEARTBEAT and step.done < step.total:
            self._last = now
            self._say(f"{step.phase}: {_count(step)}")
        if step.done >= step.total:
            self._ended = True
            self._say(f"{step.phase}: done in {_elapsed(now - self._started)}")


def _elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m {rest:02d}s"
