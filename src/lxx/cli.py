"""The lxx command"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from lxx.recipes.lint import failed, lint
from lxx.recipes.pack import PackRefused, pack


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lxx")
    commands = parser.add_subparsers(dest="command", required=True)

    recipe = commands.add_parser("recipe", help="check and publish recipes")
    actions = recipe.add_subparsers(dest="action", required=True)

    lint_ = actions.add_parser("lint", help="check a recipe directory before publishing it")
    lint_.add_argument(
        "--strict", action="store_true", help="refuse any untrusted-build-command"
    )
    lint_.add_argument("directory", nargs="?", default=".", type=Path)

    pack_ = actions.add_parser("pack", help="write the recipe's reproducible zip")
    pack_.add_argument("directory", nargs="?", default=".", type=Path)
    pack_.add_argument("-o", "--output", type=Path, help="default: dist/recipes/<slug>.zip")
    return parser


def _lint(directory: Path, *, strict: bool) -> int:
    findings = lint(directory, strict=strict)
    for finding in findings:
        print(finding)
    return 1 if failed(findings) else 0


def _pack(directory: Path, output: Path | None) -> int:
    try:
        packed, findings = pack(directory, output)
    except PackRefused as exc:
        for finding in exc.findings:
            print(finding, file=sys.stderr)
        print(f"lxx recipe pack: {exc}", file=sys.stderr)
        return 1
    for finding in findings:
        print(finding, file=sys.stderr)
    print(packed.path)
    print(f"size {packed.size}")
    print(f"sha256 {packed.sha256}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    # argparse's Namespace is untyped: narrow each value once, here
    args = vars(_parser().parse_args(argv))
    directory = args["directory"]
    assert isinstance(directory, Path)
    if args["action"] == "lint":
        strict = args["strict"]
        assert isinstance(strict, bool)
        return _lint(directory, strict=strict)
    output = args["output"]
    assert output is None or isinstance(output, Path)
    return _pack(directory, output)
