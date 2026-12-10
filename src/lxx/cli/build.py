"""The `lxx build` command"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated, Final, Literal, TextIO

import cyclopts
from cyclopts.validators import Number
from rich.console import Console

from lxx.cli.progress import LiveProgress, LogProgress, no_progress
from lxx.cli.status import built_line, phase_details, styled_status
from lxx.decks.build import build_deck
from lxx.decks.cut import TransformError
from lxx.decks.errors import BuildError, UnknownInput
from lxx.inputs.directory import InputError
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.load import load
from lxx.recipes.package import PackageError
from lxx.recipes.toml import RecipeError

OK: Final = 0
FAILED: Final = 1
USAGE: Final = 2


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


def build_command(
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
        The recipe directory
    input
        Repeatable NAME=PATH
    input_dir
        Directory for build-local inputs. Defaults to $LXX_INPUT_DIR.
    out
        Where the artifact is written.
    jobs
        Number of processes for indexing and encoding. Defaults to num CPUs.
    encoding
        The encoding to use for images.
    quiet
        Less terminal chatter.
    """
    inputs = {}

    for value in input or ():
        name, _, path = value.partition("=")
        inputs[name] = Path(path)

    workers = jobs if jobs is not None else os.process_cpu_count() or 1

    return build_and_report(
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


def build_and_report(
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
    """Run `lxx build`, given its consoles"""

    def say(line: str) -> None:
        # A key path such as [build.deck] would be read as Rich markup
        err.print(line, markup=False, highlight=False, soft_wrap=True)

    try:
        loaded = load(recipe)
    except RecipeError as exc:
        for finding in exc.findings:
            say(str(finding))
        return FAILED

    details = phase_details(loaded, encoding)
    reporter: LiveProgress | LogProgress | None = None
    if not quiet:
        reporter = (
            LiveProgress(err, details, clock)
            if err.is_terminal
            else LogProgress(say, details, clock)
        )
    try:
        with reporter if reporter is not None else nullcontext():
            step = reporter.step if reporter is not None else no_progress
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
        err.print(styled_status(built_line(built, out)), soft_wrap=True)
    elif not quiet:
        say(built_line(built, out))
    print(f"{built.sha256}  {built.container.name}", file=stdout)
    return OK
