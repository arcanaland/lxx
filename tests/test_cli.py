"""The lxx command"""

from __future__ import annotations

import hashlib
import io
import tomllib
from pathlib import Path

import pytest
import tomli_w
from decks import SLUG, setup
from rich.console import Console

from lxx.cli import FAILED, OK, USAGE, app, run


def _lxx(*tokens: str) -> int:
    code = app(list(tokens), result_action="return_value")
    assert isinstance(code, int)
    return code


def test_build_prints_one_line_and_no_progress_off_a_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out)) == OK
    captured = capsys.readouterr()
    sha256 = hashlib.sha256((s.out / f"{SLUG}.tarotdeck").read_bytes()).hexdigest()
    assert captured.out.splitlines() == [f"{sha256}  {SLUG}.tarotdeck"]
    # Only the missing-sha256 warning: no progress bar and no table
    assert captured.err.splitlines() == [f"warning: no [expect].sha256; the build is {sha256}"]


def test_input_overrides_the_input_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    monkeypatch.setenv("LXX_INPUT_DIR", str(tmp_path / "cache"))
    args = ("build", str(s.recipe), "--out", str(s.out))
    assert _lxx(*args) == FAILED
    assert "card major_arcana.00: no image" in capsys.readouterr().err
    assert _lxx(*args, "--input", f"scans={s.scans}") == OK


def test_an_unknown_input_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--input", f"x={s.scans}") == USAGE
    assert "--input x: not a build-local image input" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["scans", "=somewhere", "scans="])
def test_a_malformed_input_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _lxx("build", str(s.recipe), "--input", value)
    assert caught.value.code == USAGE


def test_findings_print_their_brackets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    manifest = tomllib.loads((s.recipe / "arcana-build.toml").read_text())
    manifest["build"]["deck"]["files"] = ["deck.toml"]
    (s.recipe / "arcana-build.toml").write_text(tomli_w.dumps(manifest))
    assert _lxx("build", str(s.recipe), "--out", str(s.out)) == FAILED
    assert capsys.readouterr().err.splitlines() == [
        "error: [build.deck].files: deck.toml would overwrite a file the build writes"
    ]


def test_a_recipe_error_prints_each_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    (s.recipe / "cards.toml").unlink()
    assert _lxx("build", str(s.recipe)) == FAILED
    assert capsys.readouterr().err.splitlines() == [
        "error: arcana-build.toml: build.images[0].cards: no such file in the recipe"
    ]


def test_a_terminal_sees_progress_and_a_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    terminal = io.StringIO()
    stdout = io.StringIO()
    err = Console(file=terminal, force_terminal=True, width=200, color_system=None)
    assert run(s.recipe, {}, s.out, err, stdout) == OK
    shown = terminal.getvalue()
    assert "back default h60" in shown
    assert "4/4" in shown
    assert f"Built {SLUG}" in shown
    assert stdout.getvalue().endswith(f"  {SLUG}.tarotdeck\n")
    for name in (str(tmp_path), "front-of-the-fool", "the-back"):
        assert name not in shown
