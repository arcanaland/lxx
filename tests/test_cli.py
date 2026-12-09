"""The lxx command"""

from __future__ import annotations

import hashlib
import io
import itertools
import re
import tomllib
from pathlib import Path

import pytest
import tomli_w
from decks import SLUG, setup
from rich.console import Console

from lxx.cli import FAILED, HEARTBEAT, OK, USAGE, app, run


def _lxx(*tokens: str) -> int:
    code = app(list(tokens), result_action="return_value")
    assert isinstance(code, int)
    return code


def _hash_line(out: Path) -> str:
    sha256 = hashlib.sha256((out / f"{SLUG}.tarotdeck").read_bytes()).hexdigest()
    return f"{sha256}  {SLUG}.tarotdeck"


def test_off_a_terminal_each_phase_prints_plain_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out)) == OK
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [_hash_line(s.out)]

    lines = captured.err.splitlines()
    starts = [line for line in lines if ": done in " not in line]
    assert [line.split(":")[0] for line in starts[:4]] == [
        "indexing",
        "writing",
        "packing",
        "hashing",
    ]
    assert starts[:2] == ["indexing: 2 files", "writing: 4 images"]
    assert re.fullmatch(r"packing: \d+\.\d MiB", starts[2])
    ends = [line.split(":")[0] for line in lines if re.search(r": done in \d+\.\ds$", line)]
    assert ends == ["indexing", "writing", "packing", "hashing"]
    assert lines[-1] == f"warning: no [expect].sha256; the build is {_hash_line(s.out)[:64]}"
    for name in (str(tmp_path), "front-of-the-fool", "the-back"):
        assert name not in captured.err


def test_quiet_prints_no_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--quiet") == OK
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [_hash_line(s.out)]
    assert captured.err.splitlines() == [
        f"warning: no [expect].sha256; the build is {_hash_line(s.out)[:64]}"
    ]


def test_a_long_phase_prints_its_count_between(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    log, stdout = io.StringIO(), io.StringIO()
    err = Console(file=log, force_terminal=False, width=200, color_system=None)
    ticks = itertools.count(step=HEARTBEAT)
    assert run(s.recipe, {}, s.out, err, stdout, clock=lambda: float(next(ticks))) == OK
    lines = log.getvalue().splitlines()
    writing = [line for line in lines if line.startswith("writing:")]
    assert writing == ["writing: 4 images", "writing: 2/4 images", "writing: done in 20.0s"]


def test_jobs_must_be_positive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _lxx("build", str(s.recipe), "--jobs", "0")
    assert caught.value.code == USAGE


def test_jobs_doesnt_change_the_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    outs = []
    for jobs in ("1", "2"):
        assert (
            _lxx("build", str(s.recipe), "--out", str(s.out), "--jobs", jobs, "--quiet") == OK
        )
        outs.append(capsys.readouterr().out)
    assert outs[0] == outs[1]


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
    for phase in ("indexing", "writing", "packing", "hashing"):
        assert phase in shown
    assert "writing back default" in shown
    assert "4/4 images" in shown
    assert f"Built {SLUG}" in shown
    assert stdout.getvalue().endswith(f"  {SLUG}.tarotdeck\n")
    for name in (str(tmp_path), "front-of-the-fool", "the-back"):
        assert name not in shown
