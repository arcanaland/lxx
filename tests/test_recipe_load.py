"""Reading a recipe directory, on invented recipes"""

from __future__ import annotations

from pathlib import Path

import pytest
import tomli_w
from recipes import PatchOp, RecipeFixture, put

from lxx.recipes.load import load
from lxx.recipes.toml import Finding, RecipeError

DECK = RecipeFixture.EXAMPLE_TAROT
LOCAL_DECK = RecipeFixture.STANDARD_TAROT


def problems(directory: Path) -> list[Finding]:
    with pytest.raises(RecipeError) as exc:
        load(directory)
    return exc.value.findings


def only(directory: Path) -> Finding:
    (finding,) = problems(directory)
    return finding


@pytest.mark.parametrize("example", RecipeFixture)
def test_every_example_loads(example: RecipeFixture) -> None:
    loaded = load(example.directory)
    assert loaded.recipe.recipe.identifier.endswith(example.value)


def test_a_deck_loads_its_card_lists() -> None:
    loaded = load(DECK.directory)
    (cards,) = loaded.cards.values()
    assert [entry.label for entry in cards.entries()] == [
        "card major_arcana.00",
        "card major_arcana.01",
        "back classic",
    ]
    assert list(loaded.cards) == ["scans"]
    assert load(RecipeFixture.EXAMPLE_TAROT_MEANINGS.directory).cards == {}


# --- the manifest ------------------------------------------------------------------


def test_no_manifest(tmp_path: Path) -> None:
    finding = only(tmp_path)
    assert (finding.file, finding.message) == ("arcana-build.toml", "no such file")


def test_a_manifest_that_isnt_utf8(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "arcana-build.toml").write_bytes(b"format = 1\n# \xff\n")
    assert only(directory).message == "not UTF-8"


def test_invalid_toml_is_placed_but_never_quoted(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "arcana-build.toml").write_text('format = 1\nVelvet Thunder = "x"\n')
    finding = only(directory)
    assert finding.message.startswith("not valid TOML (line 2, column ")
    assert "Velvet" not in str(finding)


def test_the_manifest_is_refused_before_its_includes(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path, put("/recipe/bogus", 1))
    (directory / "deck.toml").unlink()
    assert only(directory).key == "recipe.bogus"


# --- included paths -------------------------------------------------------------


def test_a_missing_include(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "ATTRIBUTION.md").unlink()
    (directory / "deck.toml").unlink()
    assert [(f.file, f.key, f.message) for f in problems(directory)] == [
        ("arcana-build.toml", "build.deck.manifest", "no such file in the recipe"),
        ("arcana-build.toml", "build.deck.files[0]", "no such file in the recipe"),
    ]


def test_an_include_that_is_a_directory(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "ATTRIBUTION.md").unlink()
    (directory / "ATTRIBUTION.md").mkdir()
    finding = only(directory)
    assert (finding.key, finding.message) == ("build.deck.files[0]", "not a regular file")


def test_a_nested_include(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path, put("/build/images/0/cards", "lists/cards.toml"))
    (directory / "lists").mkdir()
    (directory / "cards.toml").rename(directory / "lists" / "cards.toml")
    assert list(load(directory).cards) == ["scans"]


SYMLINK = "an included path doesn't pass through a symbolic link"


@pytest.mark.parametrize("inside", [True, False], ids=["inside", "outside"])
def test_an_include_that_is_a_symlink(tmp_path: Path, inside: bool) -> None:
    directory = DECK.copy(tmp_path)
    target = directory / "notes.md" if inside else tmp_path / "notes.md"
    target.write_text("# Notes\n")
    (directory / "ATTRIBUTION.md").unlink()
    (directory / "ATTRIBUTION.md").symlink_to(target)
    finding = only(directory)
    assert (finding.key, finding.message) == ("build.deck.files[0]", SYMLINK)


def test_an_include_under_a_symlinked_directory(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path, put("/build/images/0/cards", "lists/cards.toml"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (directory / "cards.toml").rename(elsewhere / "cards.toml")
    (directory / "lists").symlink_to(elsewhere)
    finding = only(directory)
    assert (finding.key, finding.message) == ("build.images[0].cards", SYMLINK)


# --- card lists ----------------------------------------------------------------


def test_a_card_list_is_validated_as_its_own_file(tmp_path: Path) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "cards.toml").write_text('[[card]]\nref = "major_arcana.00"\n')
    finding = only(directory)
    assert (finding.file, finding.key, finding.message) == (
        "cards.toml",
        "card[0].pixels",
        "required",
    )


def test_a_build_local_card_list_has_no_drops(tmp_path: Path) -> None:
    directory = LOCAL_DECK.copy(tmp_path)
    with (directory / "cards.toml").open("a") as f:
        f.write(f'\n[[drop]]\npixels = "{"d" * 64}"\nreason = "the box"\n')
    finding = only(directory)
    assert (finding.file, finding.key) == ("cards.toml", "drop[0]")


def test_a_fetched_card_list_may_have_drops() -> None:
    (cards,) = load(DECK.directory).cards.values()
    assert len(cards.drop) == 1


def _second_set(tmp_path: Path, backs: str) -> Path:
    """The fetched deck with a second, build-local image set holding these backs"""
    patches: list[PatchOp] = [
        put("/input/-", {"name": "backs", "kind": "build-local", "label": "card back scans"}),
        put(
            "/build/images/-",
            {"input": "backs", "binding": "lxx-pixels/1", "cards": "backs.toml"},
        ),
    ]
    directory = DECK.copy(tmp_path, *patches)
    (directory / "backs.toml").write_text(backs)
    return directory


def test_two_image_sets(tmp_path: Path) -> None:
    back = f'[[back]]\ndesign = "gilded"\npixels = "{"f" * 64}"\n'
    loaded = load(_second_set(tmp_path, back))
    assert list(loaded.cards) == ["scans", "backs"]


def test_an_identity_in_two_card_lists(tmp_path: Path) -> None:
    back = f'[[back]]\ndesign = "classic"\npixels = "{"f" * 64}"\n'
    finding = only(_second_set(tmp_path, back))
    assert (finding.file, finding.key, finding.message) == (
        "backs.toml",
        "back[0].design",
        "also in the card list of build.images[0]",
    )


def test_every_card_list_is_read_before_refusing(tmp_path: Path) -> None:
    directory = _second_set(tmp_path, "[[back]]\n")
    (directory / "cards.toml").write_text("[[card]]\n")
    assert {f.file for f in problems(directory)} == {"cards.toml", "backs.toml"}


# --- span and drop files ---------------------------------------------------------


BOOK = RecipeFixture.EXAMPLE_TAROT_MEANINGS
HASH = "0" * 16


def test_a_pack_loads_its_span_and_drop_files() -> None:
    loaded = load(BOOK.directory)
    assert [span.lines for span in loaded.spans["book"].span] == ["1-2", "3-10"]
    assert [drop.lines for drop in loaded.drops["book"].drop] == ["118-120"]
    assert load(DECK.directory).spans == {}


def _span(lines: str, **fields: object) -> dict[str, object]:
    return {"lines": lines, "sha256": HASH, "claim": "a heading", **fields}


@pytest.mark.parametrize(
    ("spans", "key"),
    [
        ([], "span"),
        ([_span("0")], "span[0].lines"),
        ([_span("5-3")], "span[0].lines"),
        ([_span("1", sha256="0" * 64)], "span[0].sha256"),
        ([_span("1", key="passages.text")], "span[0]"),
        ([_span("1", shape="string")], "span[0].shape"),
        ([_span("3-5"), _span("1-2")], "span[1].lines"),
        ([_span("1-3"), _span("3-5")], "span[1].lines"),
        ([_span("1", bogus=1)], "span[0].bogus"),
    ],
)
def test_a_malformed_span_file(
    tmp_path: Path, spans: list[dict[str, object]], key: str
) -> None:
    directory = BOOK.copy(tmp_path)
    (directory / "spans.toml").write_text(tomli_w.dumps({"span": spans}))
    finding = only(directory)
    assert (finding.file, finding.key) == ("spans.toml", key)


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({}, "schema"),
        ({"schema": 2}, "schema"),
        ({"schema": 1, "drop": [{"lines": "1"}]}, "drop[0].reason"),
        ({"schema": 1, "drop": [{"lines": "1", "reason": ""}]}, "drop[0].reason"),
        (
            {
                "schema": 1,
                "drop": [{"lines": "4-9", "reason": "x"}, {"lines": "1-4", "reason": "x"}],
            },
            "drop[0].lines",
        ),
    ],
)
def test_a_malformed_drop_file(tmp_path: Path, data: dict[str, object], key: str) -> None:
    directory = BOOK.copy(tmp_path)
    (directory / "drops.toml").write_text(tomli_w.dumps(data))
    finding = only(directory)
    assert (finding.file, finding.key) == ("drops.toml", key)


def test_every_broken_include_is_reported(tmp_path: Path) -> None:
    directory = BOOK.copy(tmp_path)
    (directory / "spans.toml").write_text("")
    (directory / "drops.toml").write_text("")
    assert [f.file for f in problems(directory)] == ["spans.toml", "drops.toml"]
