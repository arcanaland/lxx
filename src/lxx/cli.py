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
from typing import Annotated, Final, Literal, Self, TextIO

import cyclopts
from cyclopts.validators import Number
from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn, TimeElapsedColumn
from rich.text import Text

from lxx.decks.build import Built, build_deck
from lxx.decks.cut import TransformError
from lxx.decks.errors import BuildError, UnknownInput
from lxx.decks.plan import deck_encoding
from lxx.decks.progress import Phase, Step
from lxx.inputs.directory import InputError
from lxx.recipes.build import AssembleDeck
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.load import Loaded, load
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
}

app = cyclopts.App(name="lxx", help="Build tarot decks and esoterica packs from recipes.")


def _pairs(type_: object, values: Sequence[str] | None) -> None:
    for value in values or ():
        name, equals, path = value.partition("=")
        if not (name and equals and path):
            raise ValueError("takes NAME=PATH")


type EncodingName = Literal["png", "webp", "webp-lossless"]

ENCODINGS: Final[dict[EncodingName, Encoding]] = {
    "png": PngEncoding(format="png"),
    "webp": WebpEncoding(format="webp"),
    "webp-lossless": WebpEncoding(format="webp", lossless=True),
}
"""Each --encoding, at its format's defaults"""


@app.command
def build(
    recipe: Path = Path("."),
    /,
    *,
    input: Annotated[
        list[str] | None,
        cyclopts.Parameter(consume_multiple=False, negative=(), validator=_pairs),
    ] = None,
    input_dir: Path | None = None,
    out: Path = Path("dist"),
    jobs: Annotated[int | None, cyclopts.Parameter(validator=Number(gte=1))] = None,
    encoding: EncodingName | None = None,
    quiet: Annotated[bool, cyclopts.Parameter(negative=())] = False,
) -> int:
    """Build a recipe's deck.

    Parameters
    ----------
    recipe
        The recipe directory, holding arcana-build.toml.
    input
        NAME=PATH: find input NAME's images under PATH instead of the input directory.
        Repeatable.
    input_dir
        Where the recipe's build-local inputs are found. Defaults to $LXX_INPUT_DIR, which keeps
        the path out of a CI workflow and its logs.
    out
        Where the deck, its .tarotdeck and its provenance are written.
    jobs
        Processes that index and encode images. Defaults to the CPUs available.
    encoding
        Write the images in this encoding, at its defaults, instead of the recipe's
        [build.deck.encoding]. The deck's content, which [expect].content checks, is the same
        in every encoding. Without either, PNG.
    quiet
        Print no progress and no summary: only the hash, warnings and errors.
    """
    inputs = {}
    for value in input or ():
        name, _, path = value.partition("=")
        inputs[name] = Path(path)
    workers = jobs if jobs is not None else os.process_cpu_count() or 1
    return run(
        recipe,
        inputs,
        out,
        Console(stderr=True),
        sys.stdout,
        jobs=workers,
        quiet=quiet,
        input_dir=input_dir,
        encoding=ENCODINGS[encoding] if encoding is not None else None,
    )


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
    input_dir: Path | None = None,
    encoding: Encoding | None = None,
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

    details = _details(loaded, encoding)
    reporter: _Live | _Plain | None = None
    if not quiet:
        reporter = (
            _Live(err, details, clock) if err.is_terminal else _Plain(say, details, clock)
        )
    try:
        with reporter if reporter is not None else nullcontext():
            step = reporter.step if reporter is not None else _silent
            built = build_deck(
                loaded, out, inputs, step, jobs=jobs, input_dir=input_dir, encoding=encoding
            )
    except UnknownInput as exc:
        say(f"error: {exc}")
        return USAGE
    except (BuildError, InputError, TransformError, PackageError) as exc:
        for line in str(exc).splitlines():
            say(f"error: {line}")
        return FAILED

    for warning in built.warnings:
        say(f"warning: {warning}")
    if not quiet and err.is_terminal:
        err.print()
        err.print(_styled(_built(built, out)), soft_wrap=True)
    elif not quiet:
        say(_built(built, out))
    print(f"{built.sha256}  {built.container.name}", file=stdout)
    return OK


# ---------------------------------------------------------------------------
# Status lines
# ---------------------------------------------------------------------------

_VERB: Final = 8
_WHAT: Final = 18
_DETAIL: Final = 44

_DOING: Final[dict[Phase, str]] = {
    "indexing": "Indexing",
    "writing": "Writing",
    "packing": "Packing",
}
_DONE: Final[dict[Phase, str]] = {
    "indexing": "Indexed",
    "writing": "Wrote",
    "packing": "Packed",
}


def _status(verb: str, what: str, detail: str = "", elapsed: str = "") -> str:
    """One aligned line: the verb right-aligned, as cargo and uv do"""
    line = f"{verb:>{_VERB}} {what}"
    if detail or elapsed:
        line = f"{line:<{_VERB + 1 + _WHAT}} {detail}"
    if elapsed:
        line = f"{line:<{_VERB + 2 + _WHAT + _DETAIL}} {elapsed:>6}"
    return line.rstrip()


def _styled(line: str) -> Text:
    """A status line with its verb in bold green. Rich honours NO_COLOR."""
    text = Text(line)
    text.stylize("bold green", 0, _VERB)
    return text


def _details(loaded: Loaded, override: Encoding | None) -> dict[Phase, str]:
    """What a finished phase's line says beside its count, from the recipe"""
    slug = loaded.recipe.recipe.slug
    out: dict[Phase, str] = {"packing": f"{slug}.tarotdeck"}
    build = loaded.recipe.build
    if isinstance(build, AssembleDeck):
        entries = sum(len(loaded.cards[s.input].entries()) for s in build.images)
        heights = " ".join(f"h{h}" for h in build.deck.heights)
        encoding = _encoding(deck_encoding(build, override))
        out["writing"] = f"{entries} entries × {heights}, {encoding}"
    return out


def _encoding(encoding: Encoding) -> str:
    match encoding:
        case PngEncoding():
            return f"png level {encoding.level}"
        case WebpEncoding(lossless=True):
            return "webp lossless"
        case WebpEncoding():
            return f"webp q{encoding.quality}"


def _built(built: Built, out: Path) -> str:
    backs = "1 back" if built.backs == 1 else f"{built.backs} backs"
    cards = "1 card" if built.cards == 1 else f"{built.cards} cards"
    return _status("Built", built.slug, f"{cards}, {backs}  →  {out.as_posix().rstrip('/')}/")


def _amount(phase: Phase, n: int) -> str:
    return f"{n / _MIB:.1f}" if _UNITS[phase] == "MiB" else str(n)


def _count(step: Step) -> str:
    done, total = _amount(step.phase, step.done), _amount(step.phase, step.total)
    return f"{done}/{total} {_UNITS[step.phase]}"


def _finished(step: Step, details: dict[Phase, str], seconds: float) -> str:
    what = f"{_amount(step.phase, step.total)} {_UNITS[step.phase]}"
    return _status(_DONE[step.phase], what, details.get(step.phase, ""), _elapsed(seconds))


def _elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m {rest:02d}s"


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------


def _silent(step: Step) -> None:
    pass


class _Live:
    """A terminal: a bar while a phase runs, replaced by its status line when it ends"""

    def __init__(
        self, console: Console, details: dict[Phase, str], clock: Callable[[], float]
    ) -> None:
        self._console, self._details, self._clock = console, details, clock
        self._progress = Progress(
            TextColumn("{task.description}"),
            BarColumn(bar_width=30),
            TextColumn("{task.fields[count]}"),
            TimeElapsedColumn(),
            console=console,
            transient=True,
        )
        self._task: TaskID | None = None
        self._started = 0.0

    def __enter__(self) -> Self:
        self._progress.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._progress.stop()

    def step(self, step: Step) -> None:
        if self._task is None:
            self._task = self._progress.add_task("", count="")
            self._started = self._clock()
        verb = f"{_DOING[step.phase]:>{_VERB}}"
        self._progress.update(
            self._task,
            description=f"{verb} {step.label}" if step.label else verb,
            completed=step.done,
            total=step.total or None,
            count=_count(step),
            # An entry's label is shown as it's written, not only when the display next redraws
            refresh=bool(step.label),
        )
        if step.done >= step.total:
            self._progress.remove_task(self._task)
            self._task = None
            line = _finished(step, self._details, self._clock() - self._started)
            self._console.print(_styled(line), soft_wrap=True)


class _Plain:
    """Lines for a log: a phase's start, its count every `HEARTBEAT` seconds, and its end"""

    def __init__(
        self,
        say: Callable[[str], None],
        details: dict[Phase, str],
        clock: Callable[[], float],
    ) -> None:
        self._say, self._details, self._clock = say, details, clock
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
            what = f"{_amount(step.phase, step.total)} {_UNITS[step.phase]}"
            self._say(_status(_DOING[step.phase], what))
        elif now - self._last >= HEARTBEAT and step.done < step.total:
            self._last = now
            self._say(_status(_DOING[step.phase], _count(step)))
        if step.done >= step.total:
            self._ended = True
            self._say(_finished(step, self._details, now - self._started))
