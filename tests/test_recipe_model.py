"""The arcana-build.toml schema, on invented recipes"""

from __future__ import annotations

from pathlib import Path

import pytest
from recipes import DECK, DELETE, FETCHED, SUPPLIED, Path_, data, edit

from lxx.recipes.model import (
    Finding,
    Recipe,
    RecipeError,
    keypath,
    parse,
)

ALL = (DECK, FETCHED, SUPPLIED)


def problems(base: dict[str, object], *changes: tuple[Path_, object]) -> list[Finding]:
    with pytest.raises(RecipeError) as exc:
        parse(edit(base, *changes))
    return exc.value.findings


def only(base: dict[str, object], *changes: tuple[Path_, object]) -> Finding:
    (finding,) = problems(base, *changes)
    return finding


@pytest.mark.parametrize("fixture", ALL, ids=lambda p: p.name)
def test_fixture_round_trips(fixture: Path) -> None:
    recipe = parse(data(fixture))
    dumped = recipe.model_dump(by_alias=True, exclude_unset=True)
    assert Recipe.model_validate(dumped) == recipe


def test_fixtures_have_what_they_say() -> None:
    deck, fetched, supplied = (parse(data(f)) for f in ALL)
    assert deck.output.kind == "deck"
    assert fetched.output.kind == "esoterica"
    assert supplied.recipe.slug == "guidebook"


# --- format, before anything else ----------------------------------------------


@pytest.mark.parametrize(
    ("value", "says"),
    [
        (DELETE, "`format` is missing"),
        (0, "format 0 is unknown"),
        (2, "format 2 is unknown"),
        ("1", "`format` is a string, not an integer"),
        (True, "`format` is a boolean, not an integer"),
        (1.0, "`format` is a float, not an integer"),
    ],
)
def test_format(value: object, says: str) -> None:
    # A later format is refused by number even when other keys are wrong too
    finding = only(data(FETCHED), (("format",), value), (("recipe", "bogus"), 1))
    assert finding.key == "format"
    assert says in finding.message
    assert "this lxx reads format 1" in finding.message


# --- unknown keys at every level ------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "path"),
    [
        (FETCHED, ("bogus",)),
        (FETCHED, ("recipe", "bogus")),
        (FETCHED, ("output", "bogus")),
        (FETCHED, ("requires", "bogus")),
    ],
)
def test_unknown_key(fixture: Path, path: Path_) -> None:
    finding = only(data(fixture), (path, 1))
    assert finding.key == keypath(path)
    assert finding.message == "this lxx knows no such key"


# --- values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("recipe", "identifier"), "org.example.press/esoterica/almanac"),
        (("recipe", "identifier"), "org.example.press/recipe/"),
        (("recipe", "release"), 0),
        (("recipe", "release"), "3"),
        (("recipe", "summary"), ""),
        (("output", "kind"), "spread"),
        (("output", "version"), "1.0-3"),
        (("output", "version"), "v1"),
        (("requires", "lxx"), "newest"),
        (("requires",), DELETE),
    ],
)
def test_rejected_values(path: Path_, value: object) -> None:
    assert problems(data(FETCHED), (path, value))


def test_messages_never_quote_the_value() -> None:
    finding = only(data(FETCHED), (("output", "version"), "Velvet-Thunder"))
    assert finding.key == "output.version"
    assert "Velvet" not in str(finding)
    finding = only(data(FETCHED), (("output", "kind"), "Marble Owl"))
    assert "Marble" not in str(finding)
    finding = only(data(FETCHED), (("requires", "lxx"), "Copper Kettle"))
    assert str(finding) == (
        "error: arcana-build.toml: requires.lxx: not a PEP 440 version specifier"
    )


# --- messages -------------------------------------------------------------------


def test_keypath() -> None:
    assert keypath(("input", 0, "extract", "untrusted-build-command")) == (
        "input[0].extract.untrusted-build-command"
    )
    assert keypath(("expect", "passages.*")) == 'expect."passages.*"'
    assert keypath(("expect", "The first words of a sentence")) == 'expect."…"'
    assert keypath(()) == "-"
