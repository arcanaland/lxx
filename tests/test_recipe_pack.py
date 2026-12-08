"""`lxx recipe pack`: ADR-007 rule 4, byte for byte"""

from __future__ import annotations

import hashlib
import os
import shutil
import zipfile
from pathlib import Path

import pytest
from recipes import DECK, FETCHED, SUPPLIED, recipe

from lxx.cli import main
from lxx.recipes.pack import PackRefused, pack

# The packed deck fixture. If this moves, either the fixture changed or the
# zip rule did, and a published recipe's hash would move with it. Produced by
#   uv run --frozen lxx recipe pack tests/fixtures/recipes/deck -o "$tmp/deck.zip"
DECK_SHA256 = "e238921c8d97cc5b8a9a6e9b3aaa1ac54e857c0770a147665e71f42c61a7ac37"


def packed(directory: Path, output: Path) -> bytes:
    pack(directory, output)
    return output.read_bytes()


def test_deck_fixture_hash(tmp_path: Path) -> None:
    data = packed(DECK, tmp_path / "deck.zip")
    assert hashlib.sha256(data).hexdigest() == DECK_SHA256


@pytest.mark.parametrize("fixture", [DECK, FETCHED, SUPPLIED], ids=lambda p: p.name)
def test_twice_is_identical(tmp_path: Path, fixture: Path) -> None:
    assert packed(fixture, tmp_path / "a.zip") == packed(fixture, tmp_path / "b.zip")


def test_entries_follow_rule_4(tmp_path: Path) -> None:
    pack(DECK, tmp_path / "deck.zip")
    with zipfile.ZipFile(tmp_path / "deck.zip") as zf:
        assert zf.comment == b""
        infos = zf.infolist()
    assert [i.filename for i in infos] == [
        "ATTRIBUTION.md",
        "arcana-build.toml",
        "cards.toml",
        "deck.toml",
    ]
    for info in infos:
        assert info.compress_type == zipfile.ZIP_STORED
        assert info.date_time == (1980, 1, 1, 0, 0, 0)
        assert info.external_attr == 0o100644 << 16
        assert info.create_system == 3
        assert info.extra == b"" and info.comment == b""
        assert not info.is_dir()


def test_copy_in_another_order_with_other_mtimes_and_modes(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    for index, source in enumerate(sorted(DECK.iterdir(), reverse=True)):
        target = copy / source.name
        target.write_bytes(source.read_bytes())
        target.chmod(0o755 if index % 2 else 0o600)
        moment = 1_700_000_000.0 + index * 3_600
        os.utime(target, (moment, moment))
    # and things pack leaves out
    (copy / ".gitignore").write_text("dist/\n")
    (copy / ".git" / "objects").mkdir(parents=True)
    (copy / ".git" / "objects" / "ab").write_bytes(b"\x00\x01")
    assert packed(copy, tmp_path / "copy.zip") == packed(DECK, tmp_path / "deck.zip")


def test_nested_paths_use_slashes_and_sort_by_utf8(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK, (("build", "files"), ["b/é.md", "b/z.md", "B.md"]))
    for rel in ["b/é.md", "b/z.md", "B.md"]:
        (directory / rel).parent.mkdir(exist_ok=True)
        (directory / rel).write_text("text\n")
    (directory / "ATTRIBUTION.md").unlink()
    pack(directory, tmp_path / "out.zip")
    with zipfile.ZipFile(tmp_path / "out.zip") as zf:
        names = zf.namelist()
    assert names == ["B.md", "arcana-build.toml", "b/z.md", "b/é.md", "cards.toml", "deck.toml"]


def test_lint_error_writes_nothing(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK)
    (directory / "deck.toml").unlink()
    with pytest.raises(PackRefused) as exc:
        pack(directory, tmp_path / "out.zip")
    assert exc.value.findings
    assert not (tmp_path / "out.zip").exists()
    assert list(tmp_path.iterdir()) == [directory]


def test_output_inside_the_recipe_is_refused(tmp_path: Path) -> None:
    directory = recipe(tmp_path, DECK)
    with pytest.raises(PackRefused, match="inside the recipe directory"):
        pack(directory, directory / "dist" / "deck.zip")
    assert not (directory / "dist").exists()


def test_cli_default_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / "recipes" / "deck"
    shutil.copytree(DECK, directory)
    monkeypatch.chdir(tmp_path)
    assert main(["recipe", "pack", "recipes/deck"]) == 0
    out = capsys.readouterr().out.splitlines()
    output = Path("dist/recipes/example-majors.zip")
    assert out == [str(output), f"size {output.stat().st_size}", f"sha256 {DECK_SHA256}"]


def test_cli_refusal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    directory = recipe(tmp_path, DECK)
    (directory / "deck.toml").unlink()
    assert main(["recipe", "pack", str(directory), "-o", str(tmp_path / "x.zip")]) == 1
    err = capsys.readouterr().err
    assert "error: arcana-build.toml: build.deck:" in err
    assert "nothing written" in err
