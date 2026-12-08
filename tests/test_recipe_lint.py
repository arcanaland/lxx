"""`lxx recipe lint`, on invented recipes"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from recipes import DECK, DELETE, FETCHED, SUPPLIED, recipe

from lxx.cli import main
from lxx.recipes.lint import lint
from lxx.recipes.model import HATCH, TERMS, Finding

LONG = "word " * 56 + "x"  # 281 characters
assert len(LONG) == 281


def levels(findings: list[Finding]) -> set[tuple[str, str, str]]:
    return {(f.level, f.file, f.key) for f in findings}


@pytest.mark.parametrize("fixture", [DECK, FETCHED, SUPPLIED], ids=lambda p: p.name)
def test_fixtures_pass(fixture: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["recipe", "lint", str(fixture)]) == 0
    assert capsys.readouterr().out == ""


def test_long_string_is_an_error_only_over_a_supplied_input(tmp_path: Path) -> None:
    supplied = recipe(tmp_path / "s", SUPPLIED, (("recipe", "summary"), LONG))
    fetched = recipe(tmp_path / "f", FETCHED, (("recipe", "summary"), LONG))
    assert levels(lint(supplied)) == {("error", "arcana-build.toml", "recipe.summary")}
    assert lint(fetched) == []


def test_280_characters_is_allowed(tmp_path: Path) -> None:
    assert lint(recipe(tmp_path, SUPPLIED, (("recipe", "summary"), LONG[:280]))) == []


def test_long_string_in_an_include_and_in_a_key(tmp_path: Path) -> None:
    directory = recipe(tmp_path, SUPPLIED)
    with (directory / "spans.toml").open("a") as f:
        f.write(f'"{LONG}" = 1\n')
    found = lint(directory)
    long = [f for f in found if "281-character string" in f.message]
    assert levels(long) == {("error", "spans.toml", 'span[2]."…"')}
    # the spans schema refuses the key as well, and names it the same way
    assert ("error", "spans.toml", 'span[2]."…"') in levels([f for f in found if f not in long])


def test_non_toml_file(tmp_path: Path) -> None:
    for fixture, extra in ((SUPPLIED, {("warning", "notes.md", "-")}), (FETCHED, set())):
        directory = recipe(tmp_path / fixture.name, fixture)
        (directory / "notes.md").write_text("Some notes.\n")
        found = lint(directory)
        unreferenced = Finding(
            "warning", "notes.md", "-", "nothing references this file, and pack publishes it"
        )
        assert unreferenced in found
        assert levels(found) == {("warning", "notes.md", "-"), *extra}
        assert len(found) == 1 + len(extra)


def test_referenced_non_toml_file_over_a_supplied_input_warns(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK, (("input", 0), _supplied_scans()))
    (finding,) = lint(directory)
    assert (finding.level, finding.file) == ("warning", "ATTRIBUTION.md")
    assert "can't check it for text" in finding.message


def _supplied_scans() -> dict[str, object]:
    return {
        "name": "scans",
        "kind": "supplied",
        "accepted": [{"sha256": "a" * 64, "size": 1, "format": "zip", "label": "a scan set"}],
        "binding": "lxx-pixels/1",
        "cards": "cards.toml",
    }


def test_every_file_is_utf8(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "art").mkdir()
    (directory / "art" / "card.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    assert levels(lint(directory)) == {
        ("error", "art/card.png", "-"),
        ("warning", "art/card.png", "-"),
    }


def test_base64_run(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    with (directory / "drops.toml").open("a") as f:
        f.write(f"# {'QUJD' * 25}\n")  # 100
    (finding,) = lint(directory)
    assert (finding.level, finding.file, finding.key) == ("error", "drops.toml", "line 6")
    assert "100 base64 characters" in finding.message

    (directory / "drops.toml").write_text(
        f"schema = 1\n# {'A' * 99}\n# {'a' * 64} {'b' * 64}\n"
    )
    assert lint(directory) == []


def test_hatch_warns_and_strict_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = recipe(
        tmp_path,
        FETCHED,
        (("input", 0, "extract"), {HATCH: "sh ./extract.sh", "normalize": ["lf"]}),
    )
    (finding,) = lint(directory)
    assert (finding.level, finding.key) == ("warning", f"input[0].extract.{HATCH}")
    assert main(["recipe", "lint", str(directory)]) == 0
    assert main(["recipe", "lint", "--strict", str(directory)]) == 1
    assert capsys.readouterr().out.splitlines()[-1].startswith("error: ")


def test_hatch_build_warns(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK, (("build",), {HATCH: ["sh ./build.sh"]}))
    keys = levels(lint(directory))
    assert ("warning", "arcana-build.toml", f"build.{HATCH}") in keys
    # deck.toml and ATTRIBUTION.md are no longer named by anything
    assert ("warning", "deck.toml", "-") in keys


def test_requires_excluding_this_lxx_warns(tmp_path: Path) -> None:
    (finding,) = lint(recipe(tmp_path, FETCHED, (("requires", "lxx"), ">=9999")))
    assert (finding.level, finding.key) == ("warning", "requires.lxx")
    assert ">=9999" not in finding.message


@pytest.mark.parametrize("fixture", [DECK, FETCHED, SUPPLIED], ids=lambda p: p.name)
def test_expect_sha256_is_required_for_an_exact_recipe(tmp_path: Path, fixture: Path) -> None:
    (finding,) = lint(recipe(tmp_path, fixture, (("expect", "sha256"), DELETE)))
    assert (finding.level, finding.key) == ("error", "expect.sha256")
    assert (
        lint(recipe(tmp_path / "x", fixture, (("expect",), DELETE)))[0].key == "expect.sha256"
    )


def test_lint_reports_through_a_broken_include(tmp_path: Path) -> None:
    directory = recipe(tmp_path, SUPPLIED, (("recipe", "summary"), LONG))
    (directory / "spans.toml").write_text("[[span]]\n")
    found = levels(lint(directory))
    assert ("error", "arcana-build.toml", "recipe.summary") in found
    assert any(file == "spans.toml" for _, file, _ in found)


# --- output never quotes the recipe ---------------------------------------------


def _strings(value: object) -> Iterator[str]:
    """Every string value. Keys are named in key paths, except a key that could be prose."""
    if isinstance(value, dict):
        for inner in value.values():
            yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)
    elif isinstance(value, str):
        yield value


# lxx's own words, which a message may use whether or not a recipe does
VOCABULARY = {
    *(term for slot in TERMS.values() for term in slot),
    *("fetched", "supplied", "vendored", "esoterica", "deck", "cards", "backs"),
    *("nfc", "lf", "rstrip", "squeeze-blank", "trim", HATCH),
}


def test_no_output_line_quotes_a_string_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # One recipe the schema refuses, and one it accepts that every other check flags
    refused = recipe(
        tmp_path / "refused",
        SUPPLIED,
        (("recipe", "identifier"), "Saffron Lantern Identifier"),
        (("output", "version"), "Velvet-Thunder"),
        (("requires", "lxx"), "Copper Kettle"),
        (("input", 0, "name"), "Obsidian Name"),
        (("input", 0, "accepted", 0, "sha256"), "Cobalt Meadow"),
        (("input", 0, "extract", "step"), "Amber Sextant/1"),
        (("input", 0, "extract", "normalize"), ["Willow Cadence"]),
        (("input", 1), {"name": "second", "kind": "Mahogany Kind"}),
        (("build", "parser"), "Granite Fiddle/2"),
        (("build", "spans"), "../Tangerine Bridge.toml"),
        (("expect", "passages.*"), "Hazel Pilgrim"),
        (("expect", "Crimson Weather Station Key"), "Indigo Lighthouse"),
    )
    flagged = recipe(
        tmp_path / "flagged",
        SUPPLIED,
        (("recipe", "summary"), "Quartz " * 50),
        (("requires", "lxx"), ">=9999"),
        (("input", 0, "accepted", 0, "label"), "Juniper Harbour " * 20),
        (("input", 0, "extract"), {HATCH: "sh ./Rosewood Engine.sh", "normalize": ["lf"]}),
        (("build", "meta", "name"), "Silver Orchard " * 20),
        (("expect", "sha256"), DELETE),
    )
    (flagged / "spans.toml").write_text('[[span]]\nlines = "Plum Comet"\nsha256 = "Teal Ox"\n')
    (flagged / "notes.toml").write_text(f'note = "{"Lilac Turbine " * 30}"\n')
    (flagged / "Rosewood Engine.sh").write_text("echo Walnut Signal\n")

    assert main(["recipe", "lint", "--strict", str(refused)]) == 1
    assert main(["recipe", "lint", "--strict", str(flagged)]) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) >= 20, out

    values = set()
    for path in [*refused.rglob("*.toml"), *flagged.rglob("*.toml")]:
        values.update(_strings(tomllib.loads(path.read_text())))
    # Short values ("text", "1.0") are words any message might use. Every invented
    # value above, and every fixture's prose, is longer.
    # Each finding names its file, so an include's path may appear as that file.
    files = {p.relative_to(d).as_posix() for d in (refused, flagged) for p in d.rglob("*")}
    for value in {v for v in values - VOCABULARY - files if len(v) >= 10}:
        assert value not in out, value
        assert value.strip() not in out, value
    assert "Walnut Signal" not in out
    assert "Crimson Weather Station Key" not in out
