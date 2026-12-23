"""The arcana-build.toml schema, on invented recipes"""

from __future__ import annotations

import datetime

import pytest
from recipes import PatchOp, RecipeFixture, put, remove

from lxx.recipes import cards
from lxx.recipes.build import (
    AssembleDeck,
    AssemblePack,
    ExtractHatch,
    Hatch,
)
from lxx.recipes.encoding import PngEncoding, WebpEncoding
from lxx.recipes.load import parse
from lxx.recipes.manifest import Recipe
from lxx.recipes.terms import Binding, terms
from lxx.recipes.toml import Finding, RecipeError, keypath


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
    assert supplied.recipe.slug == "esoterica-standard-tarot-meanings"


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
        (put("/format", [1]), "format is a table, an array or a date but expected an integer"),
        (put("/format", {"v": 1}), "a table, an array or a date"),
        (put("/format", datetime.date(1979, 5, 27)), "a table, an array or a date"),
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
        put("/output/identifier", ""),
        put("/output/identifier", "org.example/esoterica/"),
        put("/output/identifier", "org.example/esoterica/.."),
        put("/output/identifier", "org.example/esoterica/two words"),
        put("/output/version", ""),
        put("/output/version", "1.0\n"),
        put("/requires/lxx", "newest"),
        remove("/requires"),
    ],
)
def test_rejected_values(patch: PatchOp) -> None:
    assert problems(RecipeFixture.EXAMPLE_TAROT_MEANINGS, patch)


@pytest.mark.parametrize(
    ("identifier", "slug"),
    [
        ("org.example/deck/example-tarot", "example-tarot"),
        ("org.example/deck/pixie/example-tarot", "example-tarot"),
        ("example-tarot", "example-tarot"),
    ],
)
def test_an_output_is_named_by_its_last_segment(identifier: str, slug: str) -> None:
    patched = RecipeFixture.EXAMPLE_TAROT.data(put("/output/identifier", identifier))
    assert parse(patched).output.slug == slug


@pytest.mark.parametrize(
    "version", ["0", "1.0", "1.0.0", "1.01", "v1", "1.0-3", "2nd printing"]
)
def test_a_version_is_free_form(version: str) -> None:
    output = parse(RecipeFixture.EXAMPLE_TAROT.data(put("/output/version", version))).output
    assert output.version == version


@pytest.mark.parametrize(
    ("example", "slug"),
    [
        (RecipeFixture.EXAMPLE_TAROT, "example-tarot"),
        (RecipeFixture.EXAMPLE_TAROT, "esoterica-example-tarot"),
        (RecipeFixture.EXAMPLE_TAROT, "deck"),
        (RecipeFixture.EXAMPLE_TAROT, "deck-"),
        (RecipeFixture.EXAMPLE_TAROT_MEANINGS, "deck-example-tarot-meanings"),
    ],
)
def test_the_slug_starts_with_the_output_kind(example: RecipeFixture, slug: str) -> None:
    finding = only(example, put("/recipe/identifier", f"org.example/recipe/{slug}"))
    assert finding.key == "recipe.identifier"
    assert "to match [output].kind" in finding.message


def test_messages_never_quote_the_value() -> None:
    finding = only(
        RecipeFixture.EXAMPLE_TAROT_MEANINGS, put("/output/version", "Velvet\nThunder")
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


# --- [[input]] -------------------------------------------------------------------

DECK = RecipeFixture.EXAMPLE_TAROT
LOCAL_DECK = RecipeFixture.STANDARD_TAROT
PACK = RecipeFixture.EXAMPLE_TAROT_MEANINGS
LOCAL_PACK = RecipeFixture.STANDARD_TAROT_MEANINGS
HASH = "e" * 64
VENDORED = {"name": "tool", "kind": "vendored", "path": "tool.sh", "sha256": HASH}


@pytest.mark.parametrize(
    ("example", "pointer", "key"),
    [
        (DECK, "/input/0/bogus", "input[0].bogus"),
        (LOCAL_PACK, "/input/0/accepted/0/bogus", "input[0].accepted[0].bogus"),
        (DECK, "/build/bogus", "build.bogus"),
        (DECK, "/build/deck/bogus", "build.deck.bogus"),
        (DECK, "/build/images/0/bogus", "build.images[0].bogus"),
        (PACK, "/build/text/0/bogus", "build.text[0].bogus"),
    ],
)
def test_unknown_key_in_the_body(example: RecipeFixture, pointer: str, key: str) -> None:
    finding = only(example, put(pointer, 1))
    assert (finding.key, finding.message) == (key, "unknown key")


def test_unknown_key_in_an_extract_hatch() -> None:
    extract = {"untrusted_build_command": "sh x.sh", "bogus": 1}
    finding = only(PACK, put("/build/text/0/extract", extract))
    assert (finding.key, finding.message) == ("build.text[0].extract.bogus", "unknown key")


def test_a_method_has_only_its_own_subtables() -> None:
    # A deck's method has no texts, so an input can't be both a text and an image input
    text = parse(PACK.data()).model_dump(by_alias=True, exclude_unset=True)["build"]["text"]
    finding = only(DECK, put("/build/text", text))
    assert (finding.key, finding.message) == ("build.text", "unknown key")
    finding = only(PACK, put("/build/images", [{"input": "book"}]))
    assert (finding.key, finding.message) == ("build.images", "unknown key")


def test_an_unknown_kind() -> None:
    finding = only(DECK, put("/input/0/kind", "supplied"))
    assert finding.key == "input[0].kind"
    assert finding.message == "an input's kind is one of fetched, build-local, vendored"


def test_a_build_local_input_has_no_url() -> None:
    finding = only(LOCAL_DECK, put("/input/0/url", ["https://example.org/scans.zip"]))
    assert finding.key == "input[0].url"


@pytest.mark.parametrize(
    ("example", "patch", "key"),
    [
        (DECK, put("/input/0/url", []), "input[0].url"),
        (DECK, put("/input/0/url/0", "http://example.org/scans.zip"), "input[0].url[0]"),
        (DECK, put("/input/0/url/0", "https://"), "input[0].url[0]"),
        (DECK, put("/input/0/sha256", "E" * 64), "input[0].sha256"),
        (DECK, put("/input/0/size", -1), "input[0].size"),
        (DECK, put("/input/0/name", "Scans"), "input[0].name"),
        (DECK, remove("/input/0/sha256"), "input[0].sha256"),
        (LOCAL_DECK, put("/input/0/label", ""), "input[0].label"),
        (LOCAL_PACK, put("/input/0/accepted", []), "input[0].accepted"),
        (LOCAL_PACK, put("/input/0/accepted/0/format", ""), "input[0].accepted[0].format"),
        (DECK, put("/input/-", {**VENDORED, "path": "/tool.sh"}), "input[1].path"),
    ],
)
def test_rejected_input_values(example: RecipeFixture, patch: PatchOp, key: str) -> None:
    assert only(example, patch).key == key


def test_accepted_is_refused_on_an_image_input() -> None:
    accepted = {"sha256": HASH, "size": 1, "format": "png"}
    finding = only(LOCAL_DECK, put("/input/0/accepted", [accepted]))
    assert finding.key == "input[0].accepted"
    assert "image input" in finding.message


def test_accepted_is_required_on_any_other_build_local_input() -> None:
    finding = only(LOCAL_PACK, remove("/input/0/accepted"))
    assert (finding.key, finding.message) == (
        "input[0].accepted",
        "required, except on an image input",
    )
    unread = {"name": "extra", "kind": "build-local", "label": "a booklet"}
    assert only(LOCAL_PACK, put("/input/-", unread)).key == "input[1].accepted"


def test_an_accepted_label_is_optional() -> None:
    parse(LOCAL_PACK.data(remove("/input/0/accepted/0/label")))


def test_input_names_are_unique() -> None:
    finding = only(DECK, put("/input/-", {**VENDORED, "name": "scans"}))
    assert (finding.key, finding.message) == ("input[1].name", "repeats the name of input[0]")


# --- terms ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("example", "pointer", "key", "known"),
    [
        (PACK, "/build/text/0/extract", "build.text[0].extract", "plain/1, mobi6-html/1"),
        (PACK, "/build/text/0/parser", "build.text[0].parser", "spans/1"),
        (DECK, "/build/images/0/binding", "build.images[0].binding", "lxx-pixels/1"),
        (DECK, "/build/method", "build.method", "assemble-pack/1, assemble-deck/1"),
    ],
)
def test_an_unknown_term(example: RecipeFixture, pointer: str, key: str, known: str) -> None:
    finding = only(example, put(pointer, "Velvet Thunder/1"))
    assert finding.key == key
    assert finding.message == f"unknown term; this tool supports {known}"


def test_bindings_are_the_card_lists() -> None:
    entry: dict[str, object] = {"back": [{"design": "classic", "pixels": HASH}]}
    for binding in terms(Binding):
        assert cards.parse(entry, binding).entries()


# --- [build] -------------------------------------------------------------------

ONE_OF = "[build] has exactly one of method or untrusted_build_command"


def test_build_has_a_method_or_a_hatch() -> None:
    finding = only(DECK, put("/build/untrusted_build_command", ["sh build.sh"]))
    assert (finding.key, finding.message) == ("build", ONE_OF)
    finding = only(DECK, put("/build", {}))
    assert (finding.key, finding.message) == ("build", ONE_OF)


def test_a_hatch_builds_any_output_and_has_no_subtables() -> None:
    hatch = {"untrusted_build_command": ["sh build.sh"]}
    for example in (DECK, PACK):
        assert isinstance(parse(example.data(put("/build", hatch))).build, Hatch)
    finding = only(DECK, put("/build", {**hatch, "deck": {"manifest": "deck.toml"}}))
    assert (finding.key, finding.message) == ("build.deck", "unknown key")
    assert only(DECK, put("/build", {"untrusted_build_command": []})).key == (
        "build.untrusted_build_command"
    )


def test_a_method_builds_its_own_kind() -> None:
    finding, identifier = problems(DECK, put("/output/kind", "esoterica"))
    assert identifier.key == "recipe.identifier"
    assert finding.key == "build.method"
    assert finding.message == 'assemble-deck/1 builds [output].kind = "deck"'
    method, _, counts = problems(PACK, put("/output/kind", "deck"))
    assert method.message == 'assemble-pack/1 builds [output].kind = "esoterica"'
    assert (counts.key, counts.message) == (
        'expect."passages.*"',
        "a deck's counts are cards and backs",
    )


def test_every_rule_reports_at_once() -> None:
    found = problems(
        LOCAL_DECK,
        put("/input/-", {**VENDORED, "name": "scans"}),
        put("/input/0/accepted", [{"sha256": HASH, "size": 1, "format": "png"}]),
        put("/expect/groups", 1),
    )
    assert [f.key for f in found] == [
        "input[1].name",
        "input[0].accepted",
        "expect.groups",
    ]


@pytest.mark.parametrize(
    ("patch", "key"),
    [
        (put("/build/deck/heights", []), "build.deck.heights"),
        (put("/build/deck/heights", [2400, 0]), "build.deck.heights[1]"),
        (put("/build/deck/heights", [2400, 2400]), "build.deck.heights"),
        (put("/build/deck/heights", [2400.0]), "build.deck.heights[0]"),
        (remove("/build/deck/manifest"), "build.deck.manifest"),
        (put("/build/images", []), "build.images"),
        (remove("/build/deck"), "build.deck"),
    ],
)
def test_rejected_deck_values(patch: PatchOp, key: str) -> None:
    assert only(DECK, patch).key == key


def test_a_decks_encoding_is_optional() -> None:
    # The fixture has no table: a builder chooses PNG
    build = parse(DECK.data()).build
    assert isinstance(build, AssembleDeck)
    assert build.deck.encoding is None


@pytest.mark.parametrize(
    ("encoding", "expected"),
    [
        ({"format": "png"}, PngEncoding(format="png", level=6)),
        ({"format": "png", "level": 0}, PngEncoding(format="png", level=0)),
        (
            {"format": "webp"},
            WebpEncoding(format="webp", lossless=False, quality=90, method=4),
        ),
        (
            {"format": "webp", "lossless": True, "quality": 100, "method": 6},
            WebpEncoding(format="webp", lossless=True, quality=100, method=6),
        ),
    ],
)
def test_a_deck_chooses_its_encoding(encoding: dict[str, object], expected: object) -> None:
    build = parse(DECK.data(put("/build/deck/encoding", encoding))).build
    assert isinstance(build, AssembleDeck)
    assert build.deck.encoding == expected


@pytest.mark.parametrize(
    ("encoding", "key", "message"),
    [
        ({}, "format", "required: png or webp"),
        ({"format": "gif"}, "format", "must be png or webp"),
        ({"format": "webp", "level": 9}, "level", "unknown key"),
        ({"format": "png", "quality": 90}, "quality", "unknown key"),
        ({"format": "png", "level": 10}, "level", None),
        ({"format": "webp", "quality": -1}, "quality", None),
        ({"format": "webp", "method": 7}, "method", None),
        ({"format": "webp", "lossless": "yes"}, "lossless", None),
    ],
)
def test_rejected_encodings(encoding: dict[str, object], key: str, message: str | None) -> None:
    finding = only(DECK, put("/build/deck/encoding", encoding))
    assert finding.key == f"build.deck.encoding.{key}"
    if message is not None:
        assert finding.message == message


@pytest.mark.parametrize(
    ("pointer", "path", "message"),
    [
        ("/build/deck/manifest", "/deck.toml", "relative, with / separators"),
        ("/build/deck/manifest", "decks\\deck.toml", "relative, with / separators"),
        ("/build/deck/files/0", "../ATTRIBUTION.md", "no .. component"),
        ("/build/deck/files/0", "a/../ATTRIBUTION.md", "no .. component"),
        ("/build/images/0/cards", ".cards.toml", "no component that starts with '.'"),
        ("/build/images/0/cards", "lists/.hidden/cards.toml", "starts with '.'"),
        ("/build/images/0/cards", "dist/cards.toml", "isn't in dist/"),
        ("/build/images/0/cards", "", "relative"),
    ],
)
def test_an_included_path(pointer: str, path: str, message: str) -> None:
    finding = only(DECK, put(pointer, path))
    assert finding.key == pointer.strip("/").replace("/0", "[0]").replace("/", ".")
    assert message in finding.message


@pytest.mark.parametrize(
    ("patch", "key"),
    [
        (put("/build/text/0/extract", 3), "build.text[0].extract"),
        (
            put("/build/text/0/extract", {"untrusted_build_command": ""}),
            "build.text[0].extract.untrusted_build_command",
        ),
        (put("/build/text/0/normalize/0", "NFC"), "build.text[0].normalize[0]"),
        (put("/build/text/0/lines", -1), "build.text[0].lines"),
        (put("/build/text/0/coverage", "most"), "build.text[0].coverage"),
        (remove("/build/text/0/spans"), "build.text[0].spans"),
        (put("/build/text", []), "build.text"),
    ],
)
def test_rejected_text_values(patch: PatchOp, key: str) -> None:
    assert only(PACK, patch).key == key


def test_a_text_extracted_by_a_hatch() -> None:
    extract = {"untrusted_build_command": 'pdftotext "$LXX_INPUT" -'}
    recipe = parse(
        LOCAL_PACK.data(
            put("/build/text/0/extract", extract), put("/build/text/0/normalize", [])
        )
    )
    assert isinstance(recipe.build, AssemblePack)
    assert isinstance(recipe.build.text[0].extract, ExtractHatch)


def test_drops_need_full_coverage() -> None:
    finding = only(PACK, put("/build/text/0/coverage", "partial"))
    assert finding.key == "build.text[0].drops"
    parse(PACK.data(put("/build/text/0/coverage", "partial"), remove("/build/text/0/drops")))


def test_build_meta_is_passed_on_unchecked() -> None:
    recipe = parse(PACK.data(put("/build/meta/anything", {"at": ["all"]})))
    assert isinstance(recipe.build, AssemblePack)
    assert recipe.build.meta["anything"] == {"at": ["all"]}


# --- what a method reads ---------------------------------------------------------


def test_a_method_reads_an_input_that_exists() -> None:
    finding = only(DECK, put("/build/images/0/input", "photos"))
    assert (finding.key, finding.message) == ("build.images[0].input", "names no [[input]]")
    assert only(PACK, put("/build/text/0/input", "booklet")).key == "build.text[0].input"


def test_a_method_reads_an_input_once() -> None:
    images = parse(DECK.data()).model_dump(by_alias=True)["build"]["images"][0]
    finding = only(DECK, put("/build/images/-", images))
    assert finding.key == "build.images[1].input"
    assert finding.message == "the input is already read at build.images[0].input"
    text = parse(PACK.data()).model_dump(by_alias=True, exclude_unset=True)["build"]["text"][0]
    assert only(PACK, put("/build/text/-", text)).key == "build.text[1].input"


@pytest.mark.parametrize(
    ("example", "pointer", "key"),
    [
        (DECK, "/build/images/0/input", "build.images[0].input"),
        (PACK, "/build/text/0/input", "build.text[0].input"),
    ],
)
def test_a_method_never_reads_a_vendored_input(
    example: RecipeFixture, pointer: str, key: str
) -> None:
    finding = only(example, put("/input/-", VENDORED), put(pointer, "tool"))
    assert finding.key == key
    assert "never a vendored one" in finding.message


def test_a_hatch_reads_a_vendored_input() -> None:
    hatch = {"untrusted_build_command": ["sh tool.sh"]}
    recipe = parse(DECK.data(put("/input/-", VENDORED), put("/build", hatch)))
    assert list(recipe.includes()) == [(("input", 1, "path"), "tool.sh")]


def test_includes_lists_every_path() -> None:
    assert list(parse(DECK.data()).includes()) == [
        (("build", "deck", "manifest"), "deck.toml"),
        (("build", "deck", "files", 0), "ATTRIBUTION.md"),
        (("build", "images", 0, "cards"), "cards.toml"),
    ]
    assert list(parse(PACK.data()).includes()) == [
        (("build", "text", 0, "spans"), "spans.toml"),
        (("build", "text", 0, "drops"), "drops.toml"),
    ]


# --- [expect] ------------------------------------------------------------------


def test_a_deck_counts_cards_and_backs_only() -> None:
    finding = only(DECK, put("/expect/passages.*", 2))
    assert (finding.key, finding.message) == (
        'expect."passages.*"',
        "a deck's counts are cards and backs",
    )
    finding = only(DECK, put("/expect/The Fool's journey", 1))
    assert finding.key == 'expect."…"'
    assert "Fool" not in str(finding)


def test_a_pack_counts_anything() -> None:
    recipe = parse(PACK.data(put("/expect/groups", 3)))
    assert recipe.expect is not None
    assert recipe.expect.counts == {"cards": 2, "passages.*": 2, "groups": 3}


@pytest.mark.parametrize(
    ("patch", "key"),
    [
        (put("/expect/cards", -1), "expect.cards"),
        (put("/expect/cards", "2"), "expect.cards"),
        (put("/expect/sha256", "x"), "expect.sha256"),
    ],
)
def test_rejected_expect_values(patch: PatchOp, key: str) -> None:
    assert only(PACK, patch).key == key


def test_a_deck_is_checked_by_its_content() -> None:
    recipe = parse(DECK.data())
    assert recipe.expect is not None
    assert recipe.expect.content == "7" * 64
    assert recipe.expect.sha256 is None
    assert recipe.expect.counts == {"cards": 2, "backs": 1}


def test_a_deck_has_no_sha256() -> None:
    finding = only(DECK, put("/expect/sha256", HASH))
    assert (finding.key, finding.message) == (
        "expect.sha256",
        "a deck is checked by [expect].content",
    )


def test_a_pack_has_no_content() -> None:
    finding = only(PACK, put("/expect/content", HASH))
    assert (finding.key, finding.message) == ("expect.content", "[expect].content is for decks")


def test_a_deck_content_is_a_hash() -> None:
    assert only(DECK, put("/expect/content", "x")).key == "expect.content"
    assert only(DECK, put("/expect/content", 2)).key == "expect.content"


def test_expect_is_optional() -> None:
    assert parse(DECK.data(remove("/expect"))).expect is None


# --- a deck's files ------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("deck.toml", "would overwrite a file the build writes"),
        ("mimetype", "would overwrite a file the build writes"),
        ("h1200/notes.md", "would overwrite a file the build writes"),
        ("ATTRIBUTION.md", "repeats build.deck.files[0]"),
        ("notes here.md", "a path in a deck can't hold a space or a line feed"),
        ("notes\nhere.md", "a path in a deck can't hold a space or a line feed"),
    ],
)
def test_a_deck_file_the_build_cant_write(path: str, message: str) -> None:
    finding = only(DECK, put("/build/deck/files/-", path))
    assert (finding.key, finding.message) == ("build.deck.files[1]", message)


def test_a_deck_file_may_look_like_a_height_the_build_doesnt_write() -> None:
    parse(DECK.data(put("/build/deck/files/-", "h60/notes.md")))
