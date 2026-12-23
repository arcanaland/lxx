"""The `lxx recipe` commands"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, TextIO

import cyclopts

from lxx.cli.build import FAILED, OK
from lxx.inputs.directory import InputError
from lxx.inputs.index import indexed_names
from lxx.recipes.lint import has_errors, lint_recipe
from lxx.recipes.pack import pack_recipe
from lxx.recipes.package import PackageError

recipe_app = cyclopts.App(name="recipe", help="Check and package recipes.")


@recipe_app.command(name="lint")
def lint_command(
    recipe: Path = Path("."),
    /,
    *,
    strict: Annotated[bool, cyclopts.Parameter(negative=())] = False,
    input_dir: Path | None = None,
) -> int:
    """Check a recipe before publishing it.

    Parameters
    ----------
    recipe
        The recipe directory
    strict
        Refuse any untrusted_build_command.
    input_dir
        Directory for build-local inputs. Defaults to $LXX_INPUT_DIR.
    """
    return _lint(recipe, input_dir, sys.stdout, strict=strict)


@recipe_app.command(name="pack")
def pack_command(
    recipe: Path = Path("."),
    /,
    *,
    output: Annotated[Path | None, cyclopts.Parameter(alias="-o")] = None,
    input_dir: Path | None = None,
) -> int:
    """Lint a recipe, then write its package.

    Parameters
    ----------
    recipe
        The recipe directory
    output
        The zip to write. Defaults to dist/recipes/, named after the recipe.
    input_dir
        Directory for build-local inputs. Defaults to $LXX_INPUT_DIR.
    """
    if _lint(recipe, input_dir, sys.stderr) != OK:
        return FAILED

    try:
        packed = pack_recipe(recipe, output)
    except PackageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return FAILED

    print(packed.path)
    print(f"size {packed.size}")
    print(f"sha256 {packed.sha256}")
    return OK


def _lint(recipe: Path, input_dir: Path | None, out: TextIO, *, strict: bool = False) -> int:
    try:
        findings = lint_recipe(recipe, strict=strict, input_names=indexed_names(input_dir))
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return FAILED

    for finding in findings:
        print(finding, file=out)

    return FAILED if has_errors(findings) else OK
