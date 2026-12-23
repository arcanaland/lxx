"""`lxx recipe lint`, on invented recipes"""

from __future__ import annotations

from pathlib import Path

import pytest
import tomli_w
from decks import setup
from images import drawn, png, write
from recipes import PatchOp, RecipeFixture, put, remove

from lxx.cli import app
from lxx.cli.build import FAILED, OK
from lxx.inputs.index import PixelIndex, indexed_names
from lxx.recipes.build import HATCH
from lxx.recipes.lint import lint_recipe

FETCHED_DECK = RecipeFixture.EXAMPLE_TAROT
FETCHED_BOOK = RecipeFixture.EXAMPLE_TAROT_MEANINGS
LOCAL_DECK = RecipeFixture.STANDARD_TAROT
LOCAL_BOOK = RecipeFixture.STANDARD_TAROT_MEANINGS

MANIFEST = "arcana-build.toml"
LONG = "word " * 56 + "x"  # 281 characters


@pytest.fixture(autouse=True)
def _no_input_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LXX_INPUT_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def _lxx(*tokens: str) -> int:
    code = app(["recipe", *tokens], result_action="return_value")
    assert isinstance(code, int)
    return code


def found(directory: Path, *, strict: bool = False) -> list[tuple[str, str, str]]:
    findings = lint_recipe(directory, strict=strict, input_names=())
    return [(f.level, f.file, f.key) for f in findings]


@pytest.mark.parametrize("example", RecipeFixture)
def test_every_example_passes(
    example: RecipeFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    assert lint_recipe(example.directory, input_names=()) == []
    assert _lxx("lint", str(example.directory)) == OK
    # Only a recipe over the builder's own files is checked against their names
    notes = capsys.readouterr().out.splitlines()
    assert len(notes) == (example in (LOCAL_DECK, LOCAL_BOOK))
    assert all(line.startswith("note: ") for line in notes)


# --- every file ------------------------------------------------------------------


def test_a_file_that_isnt_text(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path)
    write(directory / "art" / "card.png", png(drawn(4, 4)))
    assert found(directory) == [
        ("error", "art/card.png", "-"),
        ("warning", "art/card.png", "-"),
    ]


def test_an_include_that_isnt_utf8_is_reported_once(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path)
    (directory / "spans.toml").write_bytes(b"\xff")
    assert found(directory) == [("error", "spans.toml", "-")]


def test_encoded_data(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path)
    drops = directory / "drops.toml"
    drops.write_text(f"schema = 1\n# {'A' * 99}\n# {'a' * 64} {'b' * 64}\n")
    assert found(directory) == []
    drops.write_text(f"schema = 1\n# {'QUJD' * 25}\n")
    assert found(directory) == [("error", "drops.toml", "line 2")]


def test_a_file_nothing_references(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path)
    (directory / "notes.md").write_text("Some notes.\n")
    write(directory / ".git" / "HEAD", b"\xff")
    assert found(directory) == [("warning", "notes.md", "-")]


def test_invalid_toml_that_nothing_reads(tmp_path: Path) -> None:
    directory = FETCHED_DECK.copy(tmp_path)
    (directory / "deck.toml").write_text("[deck\n")
    assert found(directory) == [("error", "deck.toml", "-")]


@pytest.mark.parametrize("target", ["cards.toml", "lists"])
def test_a_symbolic_link(tmp_path: Path, target: str) -> None:
    directory = FETCHED_DECK.copy(tmp_path)
    (directory / "lists").mkdir()
    (directory / "link").symlink_to(directory / target)
    assert found(directory) == [("error", "link", "-")]


def test_a_directory_that_isnt_a_recipe(tmp_path: Path) -> None:
    assert found(tmp_path) == [("error", MANIFEST, "-")]


# --- the manifest ----------------------------------------------------------------


EXTRACT_HATCH = put("/build/text/0/extract", {HATCH: "sh ./extract.sh"})
BUILD_HATCH = put("/build", {HATCH: ["sh ./build.sh"]})


@pytest.mark.parametrize(
    ("patches", "key"),
    [
        ([EXTRACT_HATCH], f"build.text[0].extract.{HATCH}"),
        ([BUILD_HATCH], f"build.{HATCH}"),
    ],
)
def test_a_hatch_is_a_warning_and_strict_refuses_it(
    tmp_path: Path, patches: list[PatchOp], key: str
) -> None:
    directory = FETCHED_BOOK.copy(tmp_path, *patches)
    assert ("warning", MANIFEST, key) in found(directory)
    assert ("error", MANIFEST, key) in found(directory, strict=True)
    assert _lxx("lint", str(directory)) == OK
    assert _lxx("lint", "--strict", str(directory)) == FAILED


def test_a_build_hatch_has_no_exact_content_or_unread_input(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path, BUILD_HATCH, remove("/expect"))
    assert found(directory) == [
        ("warning", MANIFEST, f"build.{HATCH}"),
        ("warning", "drops.toml", "-"),
        ("warning", "spans.toml", "-"),
    ]


def test_a_recipe_for_another_lxx(tmp_path: Path) -> None:
    directory = FETCHED_BOOK.copy(tmp_path, put("/requires/lxx", ">=9999"))
    assert found(directory) == [("warning", MANIFEST, "requires.lxx")]


@pytest.mark.parametrize(
    ("example", "key"), [(FETCHED_BOOK, "sha256"), (FETCHED_DECK, "content")]
)
@pytest.mark.parametrize("whole", [True, False], ids=["no-table", "no-key"])
def test_an_exact_recipe_states_its_content(
    tmp_path: Path, example: RecipeFixture, key: str, whole: bool
) -> None:
    directory = example.copy(tmp_path, remove("/expect" if whole else f"/expect/{key}"))
    assert found(directory) == [("error", MANIFEST, f"expect.{key}")]


def test_an_input_nothing_reads(tmp_path: Path) -> None:
    extra = {
        "name": "script",
        "kind": "vendored",
        "path": "notes.md",
        "sha256": "a" * 64,
    }
    directory = FETCHED_BOOK.copy(tmp_path, put("/input/-", extra))
    (directory / "notes.md").write_text("Some notes.\n")
    assert found(directory) == [("warning", MANIFEST, "input[1]")]


# --- text from a work the builder owns ---------------------------------------------


def test_a_long_string_is_refused_only_over_a_build_local_input(tmp_path: Path) -> None:
    summary = put("/recipe/summary", LONG)
    assert found(FETCHED_BOOK.copy(tmp_path, summary)) == []
    assert found(LOCAL_BOOK.copy(tmp_path, summary)) == [("error", MANIFEST, "recipe.summary")]


def test_280_characters_pass(tmp_path: Path) -> None:
    assert found(LOCAL_BOOK.copy(tmp_path, put("/recipe/summary", LONG[:280]))) == []


def test_a_long_key_isnt_quoted(tmp_path: Path) -> None:
    directory = LOCAL_DECK.copy(tmp_path)
    with (directory / "deck.toml").open("a") as f:
        f.write(f'"{LONG}" = 1\n')
    assert found(directory) == [("error", "deck.toml", 'deck."…"')]


def test_text_is_checked_past_a_broken_include(tmp_path: Path) -> None:
    directory = LOCAL_BOOK.copy(tmp_path, put("/recipe/summary", LONG))
    (directory / "spans.toml").write_text("")
    assert found(directory) == [
        ("error", "spans.toml", "span"),
        ("error", MANIFEST, "recipe.summary"),
    ]


def test_a_file_that_isnt_toml_cant_be_checked(tmp_path: Path) -> None:
    files = put("/build/deck/files", ["ATTRIBUTION.md"])
    directory = LOCAL_DECK.copy(tmp_path, files)
    (directory / "ATTRIBUTION.md").write_text("Standard Tarot by Standard Playing Cards.\n")
    assert found(directory) == [("warning", "ATTRIBUTION.md", "-")]


def test_a_string_that_names_an_input_file(tmp_path: Path) -> None:
    names = {"the-fool.png"}
    label = put("/input/0/label", "the-fool.png")
    local = lint_recipe(LOCAL_DECK.copy(tmp_path, label), input_names=names)
    assert [(f.level, f.key) for f in local] == [("error", "input[0].label")]
    fetched = put("/recipe/summary", "the-fool.png")
    assert lint_recipe(FETCHED_DECK.copy(tmp_path, fetched), input_names=names) == []


def test_a_key_that_names_an_input_file_isnt_quoted(tmp_path: Path) -> None:
    directory = LOCAL_DECK.copy(tmp_path)
    with (directory / "deck.toml").open("a") as f:
        f.write('"the-fool.png" = 1\n')
    (finding,) = lint_recipe(directory, input_names={"the-fool.png"})
    assert finding.key == 'deck."…"'


# --- the index --------------------------------------------------------------------


def test_names_come_from_the_index_a_build_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch, put("/recipe/summary", "the-back.png"))
    assert indexed_names() is None
    # Looking for an index doesn't make one
    assert not (tmp_path / "cache").exists()

    with PixelIndex.open() as index:
        index.refresh(s.scans)

    assert indexed_names() == {"front-of-the-fool.png", "the-back.png"}
    assert indexed_names(s.recipe) is None

    monkeypatch.delenv("LXX_INPUT_DIR")
    assert indexed_names() is None
    assert _lxx("lint", str(s.recipe), "--input-dir", str(s.scans)) == FAILED
    out = capsys.readouterr().out
    assert "recipe.summary: the name of a file in the input directory" in out
    assert "the-back" not in out


def test_an_input_dir_that_isnt_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "the-private-library"
    directory = str(LOCAL_DECK.directory)
    assert _lxx("lint", directory, "--input-dir", str(missing)) == FAILED
    assert capsys.readouterr().err == "error: the input directory isn't a directory\n"


# --- no finding quotes the recipe ---------------------------------------------------


def test_no_line_quotes_a_value(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    refused = LOCAL_BOOK.copy(
        tmp_path / "refused",
        put("/recipe/identifier", "Saffron Lantern"),
        put("/requires/lxx", "Copper Kettle"),
        put("/input/0/name", "Obsidian Name"),
        put("/input/0/accepted/0/sha256", "Cobalt Meadow"),
        put("/input/-", {"name": "second", "kind": "Mahogany Kind"}),
        put("/build/text/0/extract", "Amber Sextant/1"),
        put("/build/text/0/normalize", ["Willow Cadence"]),
        put("/build/text/0/parser", "Granite Fiddle/2"),
        put("/build/text/0/spans", "../Tangerine Bridge.toml"),
        put("/expect/Crimson Weather Station", "Indigo Lighthouse"),
    )
    flagged = LOCAL_BOOK.copy(
        tmp_path / "flagged",
        put("/recipe/summary", "Quartz Harbour " * 20),
        put("/requires/lxx", ">=9999"),
        put("/build/text/0/extract", {HATCH: "sh ./Juniper.sh"}),
        remove("/expect"),
    )
    planted = [
        *("Saffron", "Copper", "Obsidian", "Cobalt", "Mahogany", "Amber", "Willow"),
        *("Granite", "Tangerine", "Crimson", "Indigo", "Quartz", ">=9999", "Juniper"),
    ]

    for directory, least in ((refused, 9), (flagged, 4)):
        assert _lxx("lint", str(directory)) == FAILED
        out = capsys.readouterr().out
        assert len(out.splitlines()) >= least
        assert not [word for word in planted if word in out]


def test_a_span_file_isnt_quoted(tmp_path: Path) -> None:
    directory = LOCAL_BOOK.copy(tmp_path)
    span = {"lines": "Velvet 1", "sha256": "Thunder", "claim": "x", "shape": "Lantern"}
    (directory / "spans.toml").write_text(tomli_w.dumps({"span": [span]}))
    findings = lint_recipe(directory, input_names=())
    assert len(findings) == 3
    assert not any(w in str(f) for f in findings for w in ("Velvet", "Thunder", "Lantern"))
