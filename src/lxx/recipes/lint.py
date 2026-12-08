"""`lxx recipe lint`: what a recipe repository's CI runs before publishing

Every finding names a file and a key path, never a string value from the
recipe, so a CI log can't carry text from the work.
"""

from __future__ import annotations

import importlib.metadata
import re
from collections.abc import Iterator
from pathlib import Path

from packaging.version import InvalidVersion, Version

from lxx.recipes.load import Member, inspect, read_toml
from lxx.recipes.model import FILE, Finding, Key, Recipe, RecipeError, keypath

# A heuristic for quoted prose in a recipe over a supplied input (RFC-006 Q5)
MAX_STRING = 280
# Encoded data. A sha256 is 64 hex characters and passes.
BASE64_RUN = re.compile(r"[A-Za-z0-9+/]{100,}")


def _strings(value: object, key: Key = ()) -> Iterator[tuple[Key, str]]:
    """Every key and string value in parsed TOML, with the key path it sits at."""
    if isinstance(value, dict):
        for name, inner in value.items():
            if isinstance(name, str):
                yield (*key, name), name
                yield from _strings(inner, (*key, name))
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            yield from _strings(inner, (*key, index))
    elif isinstance(value, str):
        yield key, value


def _text(member: Member) -> tuple[str | None, list[Finding]]:
    try:
        text = member.path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None, [
            Finding("error", member.rel, "-", "not UTF-8 text; a recipe holds text only")
        ]
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        run = BASE64_RUN.search(line)
        if run:
            found.append(
                Finding(
                    "error",
                    member.rel,
                    f"line {number}",
                    f"a run of {len(run.group())} base64 characters; a recipe holds no "
                    f"encoded data",
                )
            )
    return text, found


def _supplied(member: Member) -> list[Finding]:
    """The no-text checks for a recipe over a supplied input."""
    if not member.rel.endswith(".toml"):
        return [
            Finding(
                "warning",
                member.rel,
                "-",
                "not TOML, so lint can't check it for text from the work",
            )
        ]
    try:
        data = read_toml(member.path, member.rel)
    except RecipeError as exc:
        return exc.findings
    return [
        Finding(
            "error",
            member.rel,
            keypath(key),
            f"a {len(value)}-character string; a recipe over a supplied input holds none "
            f"over {MAX_STRING}. Shorten it or move the content out",
        )
        for key, value in _strings(data)
        if len(value) > MAX_STRING
    ]


def _running_lxx() -> Version | None:
    try:
        return Version(importlib.metadata.version("lxx"))
    except importlib.metadata.PackageNotFoundError, InvalidVersion:
        return None


def _recipe(recipe: Recipe, members: tuple[Member, ...], *, strict: bool) -> list[Finding]:
    found: list[Finding] = []

    referenced = {FILE, *(rel for _, rel, _ in recipe.includes())}
    found.extend(
        Finding(
            "warning", member.rel, "-", "nothing references this file, and pack publishes it"
        )
        for member in members
        if member.rel not in referenced
    )

    for key in recipe.hatches():
        found.append(
            Finding(
                "error" if strict else "warning",
                FILE,
                keypath(key),
                "lint can't check this command, or a script it runs, for text from the work",
            )
        )

    running = _running_lxx()
    if running is not None and not recipe.requires.specifier.contains(
        running, prereleases=True
    ):
        found.append(
            Finding(
                "warning", FILE, "requires.lxx", f"this lxx is {running}, which it excludes"
            )
        )

    if recipe.exact and (recipe.expect is None or recipe.expect.sha256 is None):
        found.append(
            Finding(
                "error",
                FILE,
                "expect.sha256",
                "missing; a recipe whose inputs are all bound exactly declares the hash of "
                "what it builds (RFC-004 Q3)",
            )
        )
    return found


def lint(directory: Path, *, strict: bool = False) -> list[Finding]:
    """Every finding for the recipe in `directory`, errors and warnings in file order."""
    result = inspect(directory)
    found = list(result.findings)

    texts: list[Member] = []
    for member in result.members:
        text, problems = _text(member)
        found.extend(problems)
        if text is not None:
            texts.append(member)

    if result.recipe is not None:
        found.extend(_recipe(result.recipe, result.members, strict=strict))
        if result.recipe.supplied:
            for member in texts:
                found.extend(_supplied(member))
    return found


def failed(findings: list[Finding]) -> bool:
    return any(finding.level == "error" for finding in findings)
