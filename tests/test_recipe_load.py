"""Reading a recipe directory: path rules and includes"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from recipes import DECK, FETCHED, SUPPLIED, Path_, recipe

from lxx.recipes.load import inspect, load, members
from lxx.recipes.model import Finding, RecipeError


def refused(directory: Path) -> list[Finding]:
    with pytest.raises(RecipeError) as exc:
        load(directory)
    return exc.value.findings


@pytest.mark.parametrize("fixture", [DECK, FETCHED, SUPPLIED], ids=lambda p: p.name)
def test_fixtures_load_with_their_includes(fixture: Path) -> None:
    loaded = load(fixture)
    for include in loaded.includes:
        assert include.path == fixture / include.rel
        assert include.path.is_file()


def test_includes_are_named_where_the_recipe_names_them() -> None:
    keys = {include.rel: include.key for include in load(DECK).includes}
    assert keys == {
        "cards.toml": ("input", 0, "cards"),
        "deck.toml": ("build", "deck"),
        "ATTRIBUTION.md": ("build", "files", 0),
    }


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("build", "spans"), "/etc/hostname"),
        (("build", "spans"), "../fetched-text/spans.toml"),
        (("build", "drops"), "sub/../../drops.toml"),
    ],
)
def test_absolute_and_dotdot_are_refused(tmp_path: Path, path: Path_, value: str) -> None:
    (finding,) = refused(recipe(tmp_path, FETCHED, (path, value)))
    assert finding.file == "arcana-build.toml"
    assert "included path" in finding.message


def test_missing_include(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "drops.toml").unlink()
    (finding,) = refused(directory)
    assert (finding.key, finding.message) == ("build.drops", "names a file that doesn't exist")


def test_include_that_is_a_directory(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK)
    (directory / "ATTRIBUTION.md").unlink()
    (directory / "ATTRIBUTION.md").mkdir()
    (finding,) = refused(directory)
    assert finding.key == "build.files[0]"


def test_symlink_to_a_file_inside(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "spans.toml").rename(directory / "real.toml")
    (directory / "spans.toml").symlink_to("real.toml")
    findings = refused(directory)
    assert Finding(
        "error", "spans.toml", "-", "a symlink; a recipe holds none (ADR-007 rule 1)"
    ) in (findings)
    assert any(f.key == "build.spans" and "symlink" in f.message for f in findings)


def test_symlink_to_a_file_outside(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    outside = tmp_path / "outside.toml"
    (directory / "spans.toml").rename(outside)
    (directory / "spans.toml").symlink_to(outside)
    assert any(f.key == "build.spans" and "symlink" in f.message for f in refused(directory))


def test_symlinked_directory(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED, (("build", "spans"), "parts/spans.toml"))
    (tmp_path / "elsewhere").mkdir()
    (directory / "spans.toml").rename(tmp_path / "elsewhere" / "spans.toml")
    (directory / "parts").symlink_to(tmp_path / "elsewhere")
    findings = refused(directory)
    assert any(f.file == "parts" and "symlink" in f.message for f in findings)
    assert any(f.key == "build.spans" and "symlink" in f.message for f in findings)


def test_unreferenced_symlink_is_refused_too(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "notes.toml").symlink_to("spans.toml")
    (finding,) = refused(directory)
    assert finding.file == "notes.toml"


def test_spans_include_must_be_spans(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "spans.toml").write_text('[[span]]\nlines = "0"\nsha256 = "x"\n')
    findings = refused(directory)
    assert {f.file for f in findings} == {"spans.toml"}
    assert {f.key for f in findings} >= {"span[0].lines", "span[0].sha256"}


def test_spans_include_with_neither_target_nor_claim(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "spans.toml").write_text(
        '[[span]]\nlines = "1"\nsha256 = "0123456789abcdef"\n'
    )
    (finding,) = refused(directory)
    assert finding.file == "spans.toml" and "`target` and `key`" in finding.message


def test_drops_include_must_be_drops(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "drops.toml").write_text('[[drop]]\nreason = "x"\n')
    files = {f.file for f in refused(directory)}
    assert files == {"drops.toml"}


def test_cards_is_read_as_toml_only(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK)
    (directory / "cards.toml").write_text("anything = 'goes'\n")
    assert load(directory).recipe.output.kind == "deck"
    (directory / "cards.toml").write_text("[[card]\n")
    (finding,) = refused(directory)
    assert finding.file == "cards.toml" and finding.message.startswith("not valid TOML")


def test_deck_is_read_as_bytes(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK)
    (directory / "deck.toml").write_text("not [ toml")
    load(directory)


@pytest.mark.parametrize(
    ("content", "says"),
    [(None, "missing"), (b"[recipe\n", "not valid TOML"), (b"\xff\xfe", "not UTF-8 text")],
)
def test_arcana_build_toml_itself(tmp_path: Path, content: bytes | None, says: str) -> None:
    directory = recipe(tmp_path, FETCHED)
    top = directory / "arcana-build.toml"
    if content is None:
        top.unlink()
    else:
        top.write_bytes(content)
    (finding,) = refused(directory)
    assert finding.file == "arcana-build.toml" and finding.message.startswith(says)


def test_inspect_keeps_the_recipe_when_an_include_is_broken(tmp_path: Path) -> None:
    directory = recipe(tmp_path, FETCHED)
    (directory / "drops.toml").unlink()
    result = inspect(directory)
    assert result.recipe is not None and result.loaded is None


def test_members_skip_dot_paths_and_sort_by_utf8(tmp_path: Path) -> None:
    for rel in ["b.toml", "a/z.toml", "Z.toml", "é.toml", ".git/config", "a/.hidden", ".env"]:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    os.mkfifo(tmp_path / "pipe")
    found, problems = members(tmp_path)
    assert [m.rel for m in found] == ["Z.toml", "a/z.toml", "b.toml", "é.toml"]
    assert [(p.file, p.message) for p in problems] == [("pipe", "not a regular file")]
