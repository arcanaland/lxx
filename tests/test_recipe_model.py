"""The arcana-build.toml schema, on invented recipes"""

from __future__ import annotations

import pytest
from recipes import PatchOp, RecipeFixture, put, remove

from lxx.recipes.model import (
    Finding,
    Recipe,
    RecipeError,
    keypath,
    parse,
)


def problems(example: RecipeFixture, *patches: PatchOp) -> list[Finding]:
    with pytest.raises(RecipeError) as exc:
        parse(example.data(*patches))

    return exc.value.findings


def only(example: RecipeFixture, *patches: PatchOp) -> Finding:
    (finding,) = problems(example, *patches)
    return finding


@pytest.mark.parametrize("example", RecipeFixture)
def test_example_round_trips(example: RecipeFixture) -> None:
    recipe = parse(example.data())
    dumped = recipe.model_dump(by_alias=True, exclude_unset=True)
    assert Recipe.model_validate(dumped) == recipe


def test_examples_have_what_they_say() -> None:
    assert parse(RecipeFixture.EXAMPLE_TAROT.data()).output.kind == "deck"
    assert parse(RecipeFixture.EXAMPLE_TAROT_MEANINGS.data()).output.kind == "esoterica"
    supplied = parse(RecipeFixture.STANDARD_TAROT_MEANINGS.data())
    assert supplied.recipe.slug == "standard-tarot-meanings"


# --- format, before anything else ----------------------------------------------


@pytest.mark.parametrize(
    ("patch", "msgs"),
    [
        (remove("/format"), "no format value found"),
        (put("/format", 0), "format value 0 is unknown"),
        (put("/format", 2), "format value 2 is unknown"),
        (put("/format", "1"), "format is a string but expected an integer"),
        (put("/format", True), "format is a boolean but expected an integer"),
        (put("/format", 1.0), "format is a float but expected an integer"),
    ],
)
def test_format(patch: PatchOp, msgs: str) -> None:
    finding = only(RecipeFixture.EXAMPLE_TAROT_MEANINGS, patch, put("/recipe/bogus", 1))
    assert finding.key == "format"
    assert msgs in finding.message


# --- unknown keys at every level ------------------------------------------------


@pytest.mark.parametrize(
    ("example", "pointer", "key"),
    [
        (RecipeFixture.EXAMPLE_TAROT_MEANINGS, "/bogus", "bogus"),
        (RecipeFixture.EXAMPLE_TAROT_MEANINGS, "/recipe/bogus", "recipe.bogus"),
        (RecipeFixture.EXAMPLE_TAROT_MEANINGS, "/output/bogus", "output.bogus"),
        (RecipeFixture.EXAMPLE_TAROT_MEANINGS, "/requires/bogus", "requires.bogus"),
    ],
)
def test_unknown_key(example: RecipeFixture, pointer: str, key: str) -> None:
    finding = only(example, put(pointer, 1))
    assert finding.key == key
    assert finding.message == "unknown key"


# --- values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "patch",
    [
        put("/recipe/identifier", "org.example/esoterica/example-tarot-meanings"),
        put("/recipe/identifier", "org.example/recipe/"),
        put("/recipe/release", 0),
        put("/recipe/release", "3"),
        put("/recipe/summary", ""),
        put("/output/kind", "spread"),
        put("/output/version", "1.0-3"),
        put("/output/version", "v1"),
        put("/requires/lxx", "newest"),
        remove("/requires"),
    ],
)
def test_rejected_values(patch: PatchOp) -> None:
    assert problems(RecipeFixture.EXAMPLE_TAROT_MEANINGS, patch)


def test_messages_never_quote_the_value() -> None:
    finding = only(
        RecipeFixture.EXAMPLE_TAROT_MEANINGS, put("/output/version", "Velvet-Thunder")
    )
    assert finding.key == "output.version"
    assert "Velvet" not in str(finding)
    finding = only(RecipeFixture.EXAMPLE_TAROT_MEANINGS, put("/output/kind", "Marble Owl"))
    assert "Marble" not in str(finding)
    finding = only(RecipeFixture.EXAMPLE_TAROT_MEANINGS, put("/requires/lxx", "Copper Kettle"))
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
