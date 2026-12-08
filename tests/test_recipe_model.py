"""The arcana-build.toml schema, on invented recipes"""

from __future__ import annotations

import typing
from pathlib import Path

import pytest
from recipes import DECK, DELETE, FETCHED, SUPPLIED, Path_, data, edit

from lxx.recipes.model import (
    HATCH,
    TERMS,
    Build,
    DeckleBuild,
    EsotericaBuild,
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
    assert deck.output.kind == "deck" and not deck.supplied and deck.exact
    assert deck.expect is not None and deck.expect.counts == {"cards": 2, "backs": 1}
    assert fetched.output.kind == "esoterica" and not fetched.supplied
    assert fetched.expect is not None and fetched.expect.counts["passages.*"] == 2
    assert supplied.supplied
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
        (FETCHED, ("input", 0, "bogus")),
        (FETCHED, ("input", 0, "extract", "bogus")),
        (FETCHED, ("input", 0, "canonical", "bogus")),
        (FETCHED, ("build", "bogus")),
        (SUPPLIED, ("input", 0, "accepted", 0, "bogus")),
        (DECK, ("input", 0, "bogus")),
        (DECK, ("build", "bogus")),
    ],
)
def test_unknown_key(fixture: Path, path: Path_) -> None:
    finding = only(data(fixture), (path, 1))
    assert finding.key == keypath(path)
    assert finding.message == "this lxx knows no such key"


def test_unknown_key_in_the_hatch_build() -> None:
    finding = only(data(DECK), (("build",), {HATCH: ["sh ./build.sh"], "deck": "deck.toml"}))
    assert finding.key == "build.deck"


def test_build_meta_is_passed_through_unchecked() -> None:
    recipe = parse(edit(data(FETCHED), (("build", "meta", "anything"), {"at": ["all"]})))
    assert isinstance(recipe.build, EsotericaBuild)
    assert recipe.build.meta["anything"] == {"at": ["all"]}


# --- terms ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "path", "slot"),
    [
        (FETCHED, ("input", 0, "extract", "step"), "extract.step"),
        (DECK, ("input", 0, "binding"), "binding"),
        (FETCHED, ("build", "parser"), "build.parser"),
        (FETCHED, ("build", "step"), "build.step"),
        (DECK, ("build", "step"), "build.step"),
    ],
)
def test_unknown_term(fixture: Path, path: Path_, slot: str) -> None:
    finding = only(data(fixture), (path, "made-up/7"))
    assert finding.key == keypath(path)
    assert finding.message == f"unknown {slot} term; this lxx knows {', '.join(TERMS[slot])}"


@pytest.mark.parametrize("fixture", ALL, ids=lambda p: p.name)
def test_unversioned_term_is_unknown(fixture: Path) -> None:
    finding = only(
        data(fixture), (("build", "step"), "deckle" if fixture == DECK else "esoterica")
    )
    assert finding.message.startswith("unknown build.step term")


def test_the_registry_and_the_build_union_agree() -> None:
    (union, _) = typing.get_args(Build)
    tags = {typing.get_args(arm)[1].tag for arm in typing.get_args(union)}
    assert tags == {*TERMS["build.step"], "hatch"}


def test_unbuilt_terms_are_accepted() -> None:
    assert not TERMS["build.step"]["deckle/1"].built
    assert isinstance(parse(data(DECK)).build, DeckleBuild)


# --- inputs ---------------------------------------------------------------------


def test_a_supplied_input_has_no_url() -> None:
    finding = only(data(SUPPLIED), (("input", 0, "url"), ["https://archive.example.org/x"]))
    assert finding.key == "input[0].url"
    assert finding.message == "a supplied input has no URL"


def test_unknown_input_kind() -> None:
    finding = only(data(FETCHED), (("input", 0, "kind"), "borrowed"))
    assert finding.key == "input[0]"
    assert finding.message == "an input's `kind` is one of fetched, supplied, vendored"


@pytest.mark.parametrize(
    ("fixture", "drop", "says"),
    [
        (FETCHED, "canonical", "`extract` and `canonical` come together"),
        (FETCHED, "extract", "`extract` and `canonical` come together"),
        (DECK, "cards", "`binding` and `cards` come together"),
        (DECK, "binding", "`binding` and `cards` come together"),
    ],
)
def test_pairs_come_together(fixture: Path, drop: str, says: str) -> None:
    findings = problems(data(fixture), (("input", 0, drop), DELETE))
    assert findings[0].key == "input[0]"
    assert says in findings[0].message


def test_an_input_is_text_or_image_not_both() -> None:
    finding = only(
        data(FETCHED),
        (("input", 0, "binding"), "lxx-pixels/1"),
        (("input", 0, "cards"), "cards.toml"),
    )
    assert finding.message == "an input yields text (`extract`) or images (`binding`), not both"


def test_an_input_with_neither_pair_is_allowed() -> None:
    extra = {"name": "notes", "kind": "vendored", "path": "notes.txt", "sha256": "a" * 64}
    recipe = parse(edit(data(FETCHED), (("input",), [*_inputs(), extra])))
    assert len(recipe.input) == 2


def _inputs() -> list[object]:
    inputs = data(FETCHED)["input"]
    assert isinstance(inputs, list)
    return list(inputs)


@pytest.mark.parametrize(
    ("extract", "says"),
    [
        ({"step": "plain/1", HATCH: "sh x.sh", "normalize": []}, "exactly one of"),
        ({"normalize": ["nfc"]}, "exactly one of"),
        ({"step": "plain/1", "normalize": ["unicode"]}, "Input should be"),
    ],
)
def test_extract(extract: dict[str, object], says: str) -> None:
    finding = only(data(FETCHED), (("input", 0, "extract"), extract))
    assert says in finding.message


def test_extract_hatch_is_allowed() -> None:
    recipe = parse(
        edit(data(FETCHED), (("input", 0, "extract"), {HATCH: "sh x.sh", "normalize": ["lf"]}))
    )
    assert list(recipe.hatches()) == [("input", 0, "extract", HATCH)]


def test_input_names() -> None:
    assert only(data(FETCHED), (("input", 0, "name"), "Book")).key == "input[0].name"
    second = {**_first(), "name": "book"}
    finding = only(data(FETCHED), (("input",), [_first(), second]))
    assert finding.key == "input[1].name"
    assert "unique" in finding.message


def _first() -> dict[str, object]:
    first = _inputs()[0]
    assert isinstance(first, dict)
    return dict(first)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("input", 0, "url"), []),
        (("input", 0, "url"), ["http://archive.example.org/x"]),
        (("input", 0, "url"), ["https://"]),
        (("input", 0, "sha256"), "A" * 64),
        (("input", 0, "sha256"), "a" * 63),
        (("input", 0, "size"), -1),
        (("input", 0, "size"), "4096"),
        (("input", 0, "canonical", "lines"), -1),
        (("input",), []),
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
        (("build",), DELETE),
        (("expect", "sha256"), "beef"),
        (("expect", "passages.*"), -1),
        (("expect", "passages.*"), True),
        (("build", "meta"), "x"),
    ],
)
def test_rejected_values(path: Path_, value: object) -> None:
    assert problems(data(FETCHED), (path, value))


@pytest.mark.parametrize(
    "value", ["/etc/passwd", "../spans.toml", "a/../../x", ".hidden/spans.toml", "a\\b", ""]
)
def test_included_path_lexical_rules(value: str) -> None:
    finding = only(data(FETCHED), (("build", "spans"), value))
    assert finding.key == "build.spans"
    assert "included path" in finding.message


def test_supplied_accepted() -> None:
    base = data(SUPPLIED)
    assert problems(base, (("input", 0, "accepted"), []))
    assert problems(base, (("input", 0, "accepted", 0, "label"), DELETE))
    assert problems(base, (("input", 0, "accepted", 0, "md5"), "0" * 32))


# --- [build] --------------------------------------------------------------------


def test_build_has_step_or_hatch() -> None:
    both = only(data(FETCHED), (("build", HATCH), ["sh build.sh"]))
    neither = only(data(FETCHED), (("build", "step"), DELETE))
    for finding in (both, neither):
        assert finding.key == "build"
        assert finding.message == f"[build] has exactly one of `step` or `{HATCH}`"


def test_hatch_build() -> None:
    recipe = parse(edit(data(DECK), (("build",), {HATCH: ["sh ./build.sh"]})))
    assert list(recipe.hatches()) == [("build", HATCH)]
    assert problems(data(DECK), (("build",), {HATCH: []}))
    assert problems(data(DECK), (("build",), {HATCH: "sh ./build.sh"}))


@pytest.mark.parametrize(
    ("fixture", "changes", "says"),
    [
        (FETCHED, ((("output", "kind"), "deck"),), "builds [output].kind"),
        (DECK, ((("output", "kind"), "esoterica"), (("expect",), {})), "builds [output].kind"),
        (
            FETCHED,
            (
                (("input", 0, "extract"), DELETE),
                (("input", 0, "canonical"), DELETE),
            ),
            "needs a text input",
        ),
        (
            DECK,
            ((("input", 0, "binding"), DELETE), (("input", 0, "cards"), DELETE)),
            "needs an image input",
        ),
    ],
)
def test_step_fits_output(
    fixture: Path, changes: tuple[tuple[Path_, object], ...], says: str
) -> None:
    finding = only(data(fixture), *changes)
    assert finding.key == "build.step"
    assert says in finding.message


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("build", "card_height_mm"), 0),
        (("build", "card_height_mm"), -1.5),
        (("build", "corner_radius_mm"), 0),
        (("build", "deck"), DELETE),
        (("build", "files"), "ATTRIBUTION.md"),
        (("build", "files"), ["../ATTRIBUTION.md"]),
    ],
)
def test_deckle_build(path: Path_, value: object) -> None:
    assert problems(data(DECK), (path, value))


def test_deckle_build_takes_whole_millimetres() -> None:
    recipe = parse(edit(data(DECK), (("build", "card_height_mm"), 120)))
    assert isinstance(recipe.build, DeckleBuild)
    assert recipe.build.card_height_mm == 120.0


# --- [expect] -------------------------------------------------------------------


def test_deck_expects_only_cards_and_backs() -> None:
    finding = only(data(DECK), (("expect", "passages.*"), 3))
    assert finding.key == 'expect."passages.*"'
    assert "only `cards`, `backs`" in finding.message


def test_esoterica_expects_any_count() -> None:
    recipe = parse(edit(data(FETCHED), (("expect", "groups"), 4), (("expect", "backs"), 0)))
    assert recipe.expect is not None
    assert recipe.expect.counts == {"cards": 2, "passages.*": 2, "groups": 4, "backs": 0}


def test_expect_is_optional_to_the_schema() -> None:
    assert parse(edit(data(FETCHED), (("expect",), DELETE))).expect is None


# --- messages -------------------------------------------------------------------


def test_keypath() -> None:
    assert keypath(("input", 0, "extract", HATCH)) == f"input[0].extract.{HATCH}"
    assert keypath(("expect", "passages.*")) == 'expect."passages.*"'
    assert keypath(("expect", "The first words of a sentence")) == 'expect."…"'
    assert keypath(()) == "-"
