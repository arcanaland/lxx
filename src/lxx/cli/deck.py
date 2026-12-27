"""The `lxx deck` commands"""

from __future__ import annotations

import os
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Final

import cyclopts
import tomli_w
from cyclopts.validators import Number

from lxx.cli.build import FAILED, OK
from lxx.decks.cut import TransformError
from lxx.decks.fit import MAX_RESIDUAL, DeckCorners, fit_deck_corners
from lxx.images.corners import CORNERS, EDGES, MIN_WINDOW
from lxx.inputs.directory import InputError, resolve, root
from lxx.inputs.index import PixelIndex
from lxx.recipes.cards import CardList, parse
from lxx.recipes.edit import EditError, write_corners
from lxx.recipes.toml import RecipeError

deck_app = cyclopts.App(name="deck", help="Tools for writing a deck's card list.")

_COLUMN: Final = 14


@deck_app.command(name="fit-corners")
def fit_corners_command(
    cards: Path,
    /,
    *,
    input_dir: Path | None = None,
    window: Annotated[int | None, cyclopts.Parameter(validator=Number(gte=MIN_WINDOW))] = None,
    write: Annotated[bool, cyclopts.Parameter(negative=())] = False,
) -> int:
    """Measure the corner_radius and masks of a card list from its images.

    Parameters
    ----------
    cards
        The card list, such as cards.toml
    input_dir
        Directory for build-local inputs. Defaults to $LXX_INPUT_DIR.
    window
        Pixels to search in from each corner. Defaults to 6% of the shorter side.
    write
        Edit the card list instead of printing TOML.
    """
    try:
        original = cards.read_bytes()
        card_list = parse(tomllib.loads(original.decode("utf-8")), CardList.binding)
        directory = resolve(root() if input_dir is None else input_dir)
        with PixelIndex.open() as index:
            fit = fit_deck_corners(
                card_list,
                directory,
                index,
                window=window,
                jobs=os.process_cpu_count() or 1,
            )

        for line in _report(fit):
            _say(line)
        if fit.radius is None or not fit.fitted:
            return _fail("no entry was fitted")

        if write:
            kept = [entry for entry in fit.fitted if not entry.flagged]
            write_corners(cards, original, fit.radius, {e.entry.identity: e.mask for e in kept})
            untouched = [e.entry for e in fit.fitted if e.flagged]
            for entry in [*untouched, *(e.entry for e in fit.unfitted)]:
                _say(f"unchanged: {entry.label}")
        else:
            print(_fitted_toml(fit.radius, fit), end="")

    except RecipeError as exc:
        for finding in exc.findings:
            _say(str(finding))
        return FAILED
    except UnicodeDecodeError:
        return _fail("the card list isn't UTF-8")
    except tomllib.TOMLDecodeError as exc:
        return _fail(f"the card list isn't valid TOML (line {exc.lineno}, column {exc.colno})")
    except (EditError, InputError, TransformError) as exc:
        return _fail(str(exc))
    except OSError as exc:
        # Its message quotes the path
        return _fail(f"can't read or write a file: {type(exc).__name__}")

    return OK


def _say(line: str) -> None:
    print(line, file=sys.stderr)


def _fail(message: str) -> int:
    for line in message.splitlines():
        _say(f"error: {line}")
    return FAILED


def _fitted_toml(radius: float, fit: DeckCorners) -> str:
    """The radius and each fitted entry's mask, to copy into a card list

    The radius is a default only if every entry has a good mask to go with it.
    """
    radius_toml = tomli_w.dumps({"corner_radius": radius})
    blocks = [f"[defaults]\n{radius_toml}"] if fit.complete else []
    for found in fit.fitted:
        entry = found.entry
        blocks.append(
            f"[[{entry.kind}]]\n"
            f"{tomli_w.dumps({entry.name_field: entry.name})}"
            f"{'' if fit.complete else radius_toml}"
            f"mask = {list(found.mask)}\n"
        )
    return "\n".join(blocks)


def _report(fit: DeckCorners) -> Iterator[str]:
    """The residuals, the warnings, what wasn't fitted and the median mask"""
    if fit.fitted:
        width = max(len(found.entry.label) for found in fit.fitted)
        yield " " * width + "".join(f"{corner.name:>{_COLUMN}}" for corner in CORNERS)
        for found in fit.fitted:
            cells = ("-" if rms is None else f"{rms:.2f}" for rms in found.residuals)
            yield f"{found.entry.label:<{width}}" + "".join(f"{c:>{_COLUMN}}" for c in cells)
        yield f"Rms residuals in pixels. Over {MAX_RESIDUAL:.1f} is flagged."

    for found in fit.fitted:
        for warning in found.warnings:
            yield f"warning: {found.entry.label}: {warning}"

    for missed in fit.unfitted:
        yield f"not fitted: {missed.entry.label}: {missed.reason}"

    if fit.median_insets is not None:
        sides = zip(EDGES, fit.median_insets, strict=True)
        yield "median mask, in pixels inside the frame: " + ", ".join(
            f"{edge} {inset:.1f}" for edge, inset in sides
        )
        for missed in fit.unfitted:
            if missed.median_mask is not None:
                yield (
                    f"  on {missed.entry.label}: mask = {list(missed.median_mask)}, "
                    f"with corner_radius = {fit.radius}"
                )
