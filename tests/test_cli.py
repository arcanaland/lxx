"""The lxx command"""

from __future__ import annotations

import hashlib
import io
import itertools
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import tomli_w
from decks import RECIPE_SLUG, SLUG, Setup, setup
from recipes import remove
from rich.console import Console

from lxx.cli import app
from lxx.cli.build import FAILED, OK, USAGE, build_and_report
from lxx.cli.progress import HEARTBEAT
from lxx.recipes.encoding import Encoding, WebpEncoding


def _lxx(*tokens: str) -> int:
    code = app(list(tokens), result_action="return_value")
    assert isinstance(code, int)
    return code


def _hash_line(out: Path) -> str:
    sha256 = hashlib.sha256((out / f"{SLUG}.tarotdeck").read_bytes()).hexdigest()
    return f"{sha256}  {SLUG}.tarotdeck"


def _content(out: Path) -> str:
    record = tomllib.loads((out / f"{RECIPE_SLUG}.provenance.toml").read_text())
    content = record["output"]["content"]
    assert isinstance(content, str)
    return content


def _log(s: Setup, clock: Callable[[], float], encoding: Encoding | None = None) -> list[str]:
    """`lxx build`'s stderr when it isn't a terminal, with a fake clock"""
    log, stdout = io.StringIO(), io.StringIO()
    err = Console(file=log, force_terminal=False, width=200, color_system=None)
    assert (
        build_and_report(s.recipe, {}, s.out, err, stdout, clock=clock, encoding=encoding) == OK
    )
    assert stdout.getvalue().splitlines() == [_hash_line(s.out)]
    return log.getvalue().splitlines()


def test_off_a_terminal_each_phase_prints_its_start_and_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    lines = _log(s, lambda: 0.0)
    mib = f"{(s.out / f'{SLUG}.tarotdeck').stat().st_size / (1 << 20):.1f}"
    out = s.out.as_posix()
    assert [" ".join(line.split()) for line in lines] == [
        "Indexing 2 files",
        "Indexed 2 files 0.0s",
        "Writing 4 images",
        "Wrote 4 images 2 entries × h120 h60, png level 9 0.0s",
        f"Packing {mib} MiB",
        f"Packed {mib} MiB {SLUG}.tarotdeck 0.0s",
        f"warning: no [expect].content; the build is {_content(s.out)}",
        f"Built {SLUG} 1 card, 1 back → {out}/",
    ]
    # Verbs right-aligned, details in one column, times in another
    finished = [lines[i] for i in (1, 3, 5)]
    assert all(line[7] != " " and line[8] == " " for line in finished)
    assert finished[1].index("2 entries") == finished[2].index(SLUG)
    assert len({len(line) for line in finished}) == 1
    for name in (str(s.scans), "front-of-the-fool", "the-back"):
        assert not any(name in line for line in lines)


def test_quiet_prints_no_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--quiet") == OK
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [_hash_line(s.out)]
    assert captured.err.splitlines() == [
        f"warning: no [expect].content; the build is {_content(s.out)}"
    ]


def test_a_long_phase_prints_its_count_between(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    ticks = itertools.count(step=HEARTBEAT)
    lines = _log(s, lambda: float(next(ticks)))
    writing = [line.split()[:3] for line in lines if "images" in line]
    assert writing == [
        ["Writing", "4", "images"],
        ["Writing", "2/4", "images"],
        ["Wrote", "4", "images"],
    ]
    assert next(line for line in lines if "Wrote" in line).endswith(" 20.0s")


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


def _images(out: Path) -> list[str]:
    return sorted(p.name for p in (out / SLUG / "h60" / "major_arcana").iterdir())


def _wrote(lines: list[str]) -> str:
    return " ".join(next(line for line in lines if line.lstrip().startswith("Wrote")).split())


@pytest.mark.parametrize(
    ("name", "file", "shown", "recorded"),
    [
        ("png", "00.png", "png level 6", {"format": "png", "level": 6}),
        (
            "webp",
            "00.webp",
            "webp q90",
            {"format": "webp", "lossless": False, "quality": 90, "method": 4},
        ),
        (
            "webp-lossless",
            "00.webp",
            "webp lossless",
            {"format": "webp", "lossless": True, "quality": 90, "method": 4},
        ),
    ],
)
def test_encoding_replaces_the_recipes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    file: str,
    shown: str,
    recorded: dict[str, object],
) -> None:
    # The fixture's own table is PNG at level 9
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--encoding", name) == OK
    assert _images(s.out) == [file]
    record = tomllib.loads((s.out / f"{RECIPE_SLUG}.provenance.toml").read_text())
    assert record["build"]["encoding"] == recorded
    assert f", {shown} " in _wrote(capsys.readouterr().err.splitlines())


def test_every_encoding_has_the_same_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    contents, files = set(), set()
    for name in ("png", "webp", "webp-lossless"):
        out = s.out / name
        assert (
            _lxx("build", str(s.recipe), "--out", str(out), "--encoding", name, "--quiet") == OK
        )
        contents.add(_content(out))
        files.add(capsys.readouterr().out)
    assert len(contents) == 1
    assert len(files) == 3


def test_a_recipe_without_an_encoding_builds_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch, remove("/build/deck/encoding"))
    assert "png level 6" in _wrote(_log(s, lambda: 0.0))
    assert _images(s.out) == ["00.png"]


def test_the_status_line_shows_the_encoding_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    lossless = WebpEncoding(format="webp", lossless=True)
    assert "webp lossless" in _wrote(_log(s, lambda: 0.0, lossless))


def test_an_unknown_encoding_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _lxx("build", str(s.recipe), "--out", str(s.out), "--encoding", "gif")
    assert caught.value.code == USAGE
    assert not s.out.exists()


def test_input_overrides_the_input_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    (empty := tmp_path / "empty").mkdir()
    monkeypatch.setenv("LXX_INPUT_DIR", str(empty))
    args = ("build", str(s.recipe), "--out", str(s.out))
    assert _lxx(*args) == FAILED
    assert "card major_arcana.00: no image" in capsys.readouterr().err
    assert _lxx(*args, "--input", f"scans={s.scans}") == OK


def test_input_dir_overrides_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    monkeypatch.setenv("LXX_INPUT_DIR", str(tmp_path / "cache"))
    args = ("build", str(s.recipe), "--out", str(s.out), "--quiet")
    assert _lxx(*args, "--input-dir", str(s.scans)) == OK
    first = capsys.readouterr().out
    # An input's own path wins over --input-dir
    assert (
        _lxx(*args, "--input-dir", str(tmp_path / "cache"), "--input", f"scans={s.scans}") == OK
    )
    assert capsys.readouterr().out == first


def test_input_dir_works_without_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    monkeypatch.delenv("LXX_INPUT_DIR")
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--input-dir", str(s.scans)) == OK


def test_no_input_directory_says_how_to_give_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    monkeypatch.delenv("LXX_INPUT_DIR")
    assert _lxx("build", str(s.recipe), "--out", str(s.out)) == FAILED
    assert capsys.readouterr().err.splitlines() == [
        "error: no input directory: pass --input-dir or set $LXX_INPUT_DIR"
    ]


def test_an_input_dir_that_isnt_one_isnt_quoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    missing = tmp_path / "the-private-library"
    assert (
        _lxx("build", str(s.recipe), "--out", str(s.out), "--input-dir", str(missing)) == FAILED
    )
    err = capsys.readouterr().err
    assert err.splitlines() == ["error: the input directory isn't a directory"]
    assert "the-private-library" not in err


def test_an_unknown_input_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _lxx("build", str(s.recipe), "--out", str(s.out), "--input", f"x={s.scans}") == USAGE
    assert "--input x: not a build-local image input" in capsys.readouterr().err


def test_an_input_takes_one_name_and_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _lxx("build", str(s.recipe), "--input", f"scans={s.scans}", f"more={s.scans}")
    assert caught.value.code == USAGE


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
        "error: arcana-build.toml: build.deck.files[0]: would overwrite a file the build writes"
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


def test_a_terminal_sees_progress_then_status_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    terminal = io.StringIO()
    stdout = io.StringIO()
    err = Console(file=terminal, force_terminal=True, width=200, color_system=None)
    assert build_and_report(s.recipe, {}, s.out, err, stdout) == OK
    shown = terminal.getvalue()
    # While running: a bar labelled by entry. After: one line per phase, then the build
    assert " Writing back default" in shown
    for line in ("Indexed 2 files", "Wrote 4 images", "Packed", f"Built {SLUG}"):
        assert line in shown
    assert "\n\n   Built" in shown
    assert stdout.getvalue().endswith(f"  {SLUG}.tarotdeck\n")
    for name in (str(s.scans), "front-of-the-fool", "the-back"):
        assert name not in shown


def test_the_bar_stays_put_as_labels_change_length(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    terminal = io.StringIO()
    err = Console(file=terminal, force_terminal=True, width=200, color_system=None)
    assert build_and_report(s.recipe, {}, s.out, err, io.StringIO()) == OK
    frames = [f for f in terminal.getvalue().split("\r") if "Writing " in f]
    labels = {f.split("Writing ", 1)[1].split("  ", 1)[0] for f in frames}
    assert len({len(label) for label in labels}) > 1, labels
    assert len({f.index("Writing ") - f.find("━") for f in frames if "━" in f}) == 1
