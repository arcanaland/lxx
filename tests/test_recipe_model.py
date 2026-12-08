"""The arcana-build.toml schema, on invented recipes"""

from __future__ import annotations

import typing
from typing import cast

import pytest
from recipes import PatchOp, RecipeFixture, put, remove

from lxx.recipes.model import (
    HATCH,
    TERMS,
    Build,
    DeckleBuild,
    EsotericaBuild,
    Finding,
    HatchBuild,
    Recipe,
    RecipeError,
    keypath,
    parse,
)

DECK = RecipeFixture.EXAMPLE_TAROT
FETCHED = RecipeFixture.EXAMPLE_TAROT_MEANINGS
SUPPLIED = RecipeFixture.STANDARD_TAROT_MEANINGS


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
    deck, fetched, supplied = (parse(example.data()) for example in (DECK, FETCHED, SUPPLIED))
    assert deck.output.kind == "deck" and deck.input[0].is_image
    assert deck.expect is not None and deck.expect.counts == {"cards": 2, "backs": 1}
    assert fetched.output.kind == "esoterica" and fetched.input[0].kind == "fetched"
    assert fetched.expect is not None and fetched.expect.counts["passages.*"] == 2
    assert supplied.input[0].kind == "supplied" and supplied.input[0].is_text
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
        (FETCHED, "/input/0/bogus", "input[0].bogus"),
        (FETCHED, "/input/0/extract/bogus", "input[0].extract.bogus"),
        (FETCHED, "/input/0/canonical/bogus", "input[0].canonical.bogus"),
        (FETCHED, "/build/bogus", "build.bogus"),
        (SUPPLIED, "/input/0/accepted/0/bogus", "input[0].accepted[0].bogus"),
        (DECK, "/input/0/bogus", "input[0].bogus"),
        (DECK, "/build/bogus", "build.bogus"),
    ],
)
def test_unknown_key(example: RecipeFixture, pointer: str, key: str) -> None:
    finding = only(example, put(pointer, 1))
    assert finding.key == key
    assert finding.message == "unknown key"


def test_unknown_key_in_the_hatch_build() -> None:
    finding = only(DECK, put("/build", {HATCH: ["sh ./build.sh"], "deck": "deck.toml"}))
    assert finding.key == "build.deck"


def test_build_meta_is_passed_through_unchecked() -> None:
    recipe = parse(FETCHED.data(put("/build/meta/anything", {"at": ["all"]})))
    assert isinstance(recipe.build, EsotericaBuild)
    assert recipe.build.meta["anything"] == {"at": ["all"]}


# --- terms ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("example", "pointer", "key", "slot"),
    [
        (FETCHED, "/input/0/extract/step", "input[0].extract.step", "extract.step"),
        (DECK, "/input/0/binding", "input[0].binding", "binding"),
        (FETCHED, "/build/parser", "build.parser", "build.parser"),
        (FETCHED, "/build/step", "build.step", "build.step"),
        (DECK, "/build/step", "build.step", "build.step"),
    ],
)
def test_unknown_term(example: RecipeFixture, pointer: str, key: str, slot: str) -> None:
    finding = only(example, put(pointer, "made-up/7"))
    assert finding.key == key
    assert (
        finding.message == f"unknown {slot} term; this tool supports {', '.join(TERMS[slot])}"
    )


@pytest.mark.parametrize("example", RecipeFixture)
def test_unversioned_term_is_unknown(example: RecipeFixture) -> None:
    step = "deckle" if example is DECK else "esoterica"
    finding = only(example, put("/build/step", step))
    assert finding.message.startswith("unknown build.step term")


def test_the_registry_and_the_build_union_agree() -> None:
    (union, _) = typing.get_args(Build)
    tags = {typing.get_args(arm)[1].tag for arm in typing.get_args(union)}
    assert tags == {*TERMS["build.step"], "hatch"}


def test_unbuilt_terms_are_accepted() -> None:
    assert not TERMS["build.step"]["deckle/1"].built
    assert isinstance(parse(DECK.data()).build, DeckleBuild)


# --- inputs ---------------------------------------------------------------------


def _first(example: RecipeFixture) -> dict[str, object]:
    inputs = cast(list[dict[str, object]], example.data()["input"])
    return dict(inputs[0])


def test_a_supplied_input_has_no_url() -> None:
    finding = only(SUPPLIED, put("/input/0/url", ["https://archive.example.org/x"]))
    assert finding.key == "input[0].url"
    assert finding.message == "a supplied input has no URL"


def test_unknown_input_kind() -> None:
    finding = only(FETCHED, put("/input/0/kind", "borrowed"))
    assert finding.key == "input[0]"
    assert finding.message == "an input's `kind` is one of fetched, supplied, vendored"


@pytest.mark.parametrize(
    ("example", "drop", "says"),
    [
        (FETCHED, "canonical", "`extract` and `canonical` come together"),
        (FETCHED, "extract", "`extract` and `canonical` come together"),
        (DECK, "cards", "`binding` and `cards` come together"),
        (DECK, "binding", "`binding` and `cards` come together"),
    ],
)
def test_pairs_come_together(example: RecipeFixture, drop: str, says: str) -> None:
    findings = problems(example, remove(f"/input/0/{drop}"))
    assert findings[0].key == "input[0]"
    assert says in findings[0].message


def test_an_input_is_text_or_image_not_both() -> None:
    finding = only(
        FETCHED, put("/input/0/binding", "lxx-pixels/1"), put("/input/0/cards", "cards.toml")
    )
    assert finding.message == "an input yields text (`extract`) or images (`binding`), not both"


def test_an_input_with_neither_pair_is_allowed() -> None:
    notes = {"name": "notes", "kind": "vendored", "path": "notes.txt", "sha256": "a" * 64}
    recipe = parse(FETCHED.data(put("/input/-", notes)))
    assert len(recipe.input) == 2


@pytest.mark.parametrize(
    ("extract", "says"),
    [
        ({"step": "plain/1", HATCH: "sh x.sh", "normalize": []}, "exactly one of"),
        ({"normalize": ["nfc"]}, "exactly one of"),
        ({"step": "plain/1", "normalize": ["unicode"]}, "Input should be"),
    ],
)
def test_extract(extract: dict[str, object], says: str) -> None:
    finding = only(FETCHED, put("/input/0/extract", extract))
    assert says in finding.message


def test_extract_hatch_is_allowed() -> None:
    recipe = parse(
        FETCHED.data(put("/input/0/extract", {HATCH: "sh x.sh", "normalize": ["lf"]}))
    )
    extract = recipe.input[0].extract
    assert extract is not None and extract.untrusted_build_command == "sh x.sh"


def test_input_names() -> None:
    assert only(FETCHED, put("/input/0/name", "Book")).key == "input[0].name"
    finding = only(FETCHED, put("/input/-", _first(FETCHED)))
    assert finding.key == "input[1].name"
    assert "unique" in finding.message


def test_supplied_accepted() -> None:
    assert problems(SUPPLIED, put("/input/0/accepted", []))
    assert problems(SUPPLIED, remove("/input/0/accepted/0/label"))
    assert problems(SUPPLIED, put("/input/0/accepted/0/md5", "0" * 32))


@pytest.mark.parametrize(
    "value", ["/etc/passwd", "../spans.toml", "a/../../x", ".hidden/spans.toml", "a\\b", ""]
)
def test_included_path_lexical_rules(value: str) -> None:
    finding = only(FETCHED, put("/build/spans", value))
    assert finding.key == "build.spans"
    assert "included path" in finding.message


# --- [build] --------------------------------------------------------------------


def test_build_has_step_or_hatch() -> None:
    both = only(FETCHED, put(f"/build/{HATCH}", ["sh build.sh"]))
    neither = only(FETCHED, remove("/build/step"))
    for finding in (both, neither):
        assert finding.key == "build"
        assert finding.message == f"[build] has exactly one of `step` or `{HATCH}`"


def test_hatch_build() -> None:
    recipe = parse(DECK.data(put("/build", {HATCH: ["sh ./build.sh"]})))
    assert isinstance(recipe.build, HatchBuild)
    assert problems(DECK, put("/build", {HATCH: []}))
    assert problems(DECK, put("/build", {HATCH: "sh ./build.sh"}))


@pytest.mark.parametrize(
    ("example", "patches", "says"),
    [
        (FETCHED, (put("/output/kind", "deck"),), "builds [output].kind"),
        (DECK, (put("/output/kind", "esoterica"), put("/expect", {})), "builds [output].kind"),
        (
            FETCHED,
            (remove("/input/0/extract"), remove("/input/0/canonical")),
            "needs a text input",
        ),
        (
            DECK,
            (remove("/input/0/binding"), remove("/input/0/cards")),
            "needs an image input",
        ),
    ],
)
def test_step_fits_output(
    example: RecipeFixture, patches: tuple[PatchOp, ...], says: str
) -> None:
    finding = only(example, *patches)
    assert finding.key == "build.step"
    assert says in finding.message


@pytest.mark.parametrize(
    "patch",
    [
        put("/build/card_height_mm", 0),
        put("/build/card_height_mm", -1.5),
        put("/build/corner_radius_mm", 0),
        remove("/build/deck"),
        put("/build/files", "ATTRIBUTION.md"),
        put("/build/files", ["../ATTRIBUTION.md"]),
    ],
)
def test_deckle_build(patch: PatchOp) -> None:
    assert problems(DECK, patch)


def test_deckle_build_takes_whole_millimetres() -> None:
    recipe = parse(DECK.data(put("/build/card_height_mm", 120)))
    assert isinstance(recipe.build, DeckleBuild)
    assert recipe.build.card_height_mm == 120.0


# --- [expect] -------------------------------------------------------------------


def test_deck_expects_only_cards_and_backs() -> None:
    finding = only(DECK, put("/expect/passages.*", 3))
    assert finding.key == 'expect."passages.*"'
    assert "only `cards`, `backs`" in finding.message


def test_esoterica_expects_any_count() -> None:
    recipe = parse(FETCHED.data(put("/expect/groups", 4), put("/expect/backs", 0)))
    assert recipe.expect is not None
    assert recipe.expect.counts == {"cards": 2, "passages.*": 2, "groups": 4, "backs": 0}


def test_expect_is_optional_to_the_schema() -> None:
    assert parse(FETCHED.data(remove("/expect"))).expect is None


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
        put("/input/0/url", []),
        put("/input/0/url", ["http://archive.example.org/x"]),
        put("/input/0/url", ["https://"]),
        put("/input/0/sha256", "A" * 64),
        put("/input/0/sha256", "a" * 63),
        put("/input/0/size", -1),
        put("/input/0/size", "4096"),
        put("/input/0/canonical/lines", -1),
        put("/input", []),
        remove("/build"),
        put("/expect/sha256", "beef"),
        put("/expect/passages.*", -1),
        put("/expect/passages.*", True),
        put("/build/meta", "x"),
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
    assert keypath(("input", 0, "extract", HATCH)) == f"input[0].extract.{HATCH}"
    assert keypath(("expect", "passages.*")) == 'expect."passages.*"'
    assert keypath(("expect", "The first words of a sentence")) == 'expect."…"'
    assert keypath(()) == "-"
