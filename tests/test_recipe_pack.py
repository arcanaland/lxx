"""`lxx recipe pack`, on invented recipes"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest
from recipes import RecipeFixture, put

from lxx.cli import app
from lxx.cli.build import FAILED, OK
from lxx.recipes.pack import pack_recipe
from lxx.recipes.package import PackageError

DECK = RecipeFixture.EXAMPLE_TAROT

# The package's bytes are the same on every machine and in every later lxx
DECK_SHA256 = "32d410d4df716648ca7b0d06a01489105fb0026199d46a65910f19e5dcc206f2"


def _pack(*tokens: str) -> int:
    code = app(["recipe", "pack", *tokens], result_action="return_value")
    assert isinstance(code, int)
    return code


def test_the_package_is_pinned(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "new" / "deck.zip"
    assert _pack(str(DECK.directory), "-o", str(out)) == OK
    data = out.read_bytes()
    assert hashlib.sha256(data).hexdigest() == DECK_SHA256
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        str(out),
        f"size {len(data)}",
        f"sha256 {DECK_SHA256}",
    ]
    assert captured.err == ""
    assert [path.name for path in out.parent.iterdir()] == ["deck.zip"]

    with zipfile.ZipFile(out) as archive:
        assert archive.namelist() == [
            "ATTRIBUTION.md",
            "arcana-build.toml",
            "cards.toml",
            "deck.toml",
        ]


def test_the_default_output_is_named_after_the_recipe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert _pack(str(DECK.directory)) == OK
    assert (tmp_path / "dist" / "deck-example-tarot.zip").is_file()


def test_a_recipe_with_a_lint_error_isnt_packed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = DECK.copy(tmp_path, put("/expect", {}))
    out = tmp_path / "out" / "deck.zip"
    assert _pack(str(directory), "-o", str(out)) == FAILED
    assert not out.parent.exists()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: arcana-build.toml: expect.content: ")


def test_a_warning_doesnt_stop_a_pack(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = DECK.copy(tmp_path)
    (directory / "notes.md").write_text("Some notes.\n")
    assert _pack(str(directory), "-o", str(tmp_path / "deck.zip")) == OK
    assert capsys.readouterr().err.startswith("warning: notes.md: ")


def test_linting_then_packing_in_the_recipe_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(DECK.copy(tmp_path))
    # The second time, the first package is in dist/
    for _ in range(2):
        assert app(["recipe", "lint"], result_action="return_value") == OK
        assert _pack() == OK
        captured = capsys.readouterr()
        assert captured.out.splitlines()[0] == "dist/deck-example-tarot.zip"
        assert captured.out.splitlines()[2] == f"sha256 {DECK_SHA256}"
        assert captured.err == ""


def test_an_output_inside_the_recipe_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = DECK.copy(tmp_path)
    monkeypatch.chdir(directory)
    assert _pack("-o", "deck.zip") == FAILED
    assert capsys.readouterr().err.splitlines() == [
        "error: that would put the zip inside the recipe. Try -o dist/deck-example-tarot.zip"
    ]
    assert not (directory / "deck.zip").exists()


def test_an_output_that_cant_be_written_leaves_nothing(tmp_path: Path) -> None:
    (out := tmp_path / "deck.zip").mkdir()
    with pytest.raises(PackageError, match="can't write"):
        pack_recipe(DECK.directory, out)
    assert list(tmp_path.iterdir()) == [out]
