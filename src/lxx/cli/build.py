"""The `lxx build` command"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Final, Literal, TextIO

import cyclopts
from cyclopts import Token
from cyclopts.validators import Number
from rich.console import Console

from lxx.cli.progress import pick_progress, print_plain
from lxx.cli.status import phase_details, widest_label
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


def _input_paths(type_: object, tokens: Sequence[Token]) -> dict[str, Path]:
    """Each --input NAME=PATH, as NAME: PATH. A repeated NAME takes its last PATH."""
    paths: dict[str, Path] = {}
    for token in tokens:
        name, equals, path = token.value.partition("=")
        if not (name and equals and path):
            raise ValueError("takes NAME=PATH")
        paths[name] = Path(path)
    return paths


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
        dict[str, Path] | None,
        # One NAME=PATH per --input, repeatable, and never --input.NAME
        cyclopts.Parameter(
            converter=_input_paths,
            n_tokens=-1,
            consume_multiple=False,
            accepts_keys=False,
            negative=(),
        ),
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
    workers = jobs if jobs is not None else os.process_cpu_count() or 1

    return build_and_report(
        recipe,
        input or {},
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
        print_plain(err, line)

    try:
        loaded = load(recipe)
    except RecipeError as exc:
        for finding in exc.findings:
            say(str(finding))
        return FAILED

    progress = pick_progress(
        err,
        phase_details(loaded, encoding),
        clock,
        quiet=quiet,
        label_width=widest_label(loaded),
    )
    try:
        with progress:
            built = build_deck(
                loaded,
                out,
                inputs,
                progress.step,
                jobs=jobs,
                input_dir=input_dir,
                encoding=encoding,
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
    progress.finished(built, out)
    print(f"{built.sha256}  {built.container.name}", file=stdout)
    return OK
