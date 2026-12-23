"""The stored zip and the recipe package"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from lxx.archive import DECK_MIMETYPE, write_zip, zip_size
from lxx.recipes.package import PackageError, create_package, package_files


def _zip(items: list[tuple[str, Path | bytes]]) -> bytes:
    out = io.BytesIO()
    write_zip(items, out)
    return out.getvalue()


def test_entries_are_stored_with_a_fixed_time_and_mode(tmp_path: Path) -> None:
    (tmp_path / "b.txt").write_bytes(b"from a file")
    data = _zip([("mimetype", DECK_MIMETYPE.encode()), ("a/b.txt", tmp_path / "b.txt")])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        assert [i.filename for i in infos] == ["mimetype", "a/b.txt"]
        assert archive.read("a/b.txt") == b"from a file"
        assert archive.comment == b""
        for info in infos:
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.external_attr == 0o100644 << 16
            assert info.create_system == 3
            assert info.extra == b""
            assert info.comment == b""


def test_mimetype_first_sits_at_a_fixed_offset() -> None:
    data = _zip([("mimetype", DECK_MIMETYPE.encode()), ("deck.toml", b"")])
    assert data[:4] == b"PK\x03\x04"
    assert data[30:38] == b"mimetype"
    assert data[38 : 38 + len(DECK_MIMETYPE)] == DECK_MIMETYPE.encode()


def test_a_repeated_name_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot repeat"):
        _zip([("a", b""), ("a", b"")])


def test_archive_bytes_are_pinned() -> None:
    data = _zip([("mimetype", DECK_MIMETYPE.encode()), ("a.txt", b"a\n"), ("b/c.txt", b"c\n")])
    assert hashlib.sha256(data).hexdigest() == (
        "58b3861714b2e48d93842e37fe6274741281335217f0858a06176e84c66f04b9"
    )


# ---------------------------------------------------------------------------
# The recipe package
# ---------------------------------------------------------------------------


def _tree(directory: Path, names: list[str]) -> Path:
    for name in names:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{name}\n")
    return directory


FILES = ["arcana-build.toml", "cards.toml", "notes/z.md", "notes/a.md", "Z.md", "é.md"]


def test_entries_leave_out_dot_paths_and_sort_by_utf8(tmp_path: Path) -> None:
    recipe = _tree(
        tmp_path / "r", [*FILES, ".editorconfig", ".git/HEAD", "notes/.hidden", "dist/a.zip"]
    )
    names = [name for name, _ in package_files(recipe)]
    assert names == sorted(FILES, key=str.encode)
    assert names[0] == "Z.md" and names[-1] == "é.md"


def test_only_dist_at_the_root_is_left_out(tmp_path: Path) -> None:
    recipe = _tree(tmp_path / "r", ["arcana-build.toml", "notes/dist/a.md", "dist.md"])
    (recipe / "dist").symlink_to(tmp_path)
    names = [name for name, _ in package_files(recipe)]
    assert names == ["arcana-build.toml", "dist.md", "notes/dist/a.md"]


def test_the_package_ignores_order_times_and_modes(tmp_path: Path) -> None:
    first = _tree(tmp_path / "first", FILES)
    second = _tree(tmp_path / "second", list(reversed(FILES)))
    for i, (name, path) in enumerate(package_files(second)):
        path.chmod(0o600 if i % 2 else 0o755)
        os.utime(path, (1_700_000_000 + i, 1_700_000_000 + i))
        assert name
    assert create_package(first) == create_package(second)


@pytest.mark.parametrize("target", ["cards.toml", "notes"])
def test_a_symbolic_link_is_refused(tmp_path: Path, target: str) -> None:
    recipe = _tree(tmp_path / "r", FILES)
    (recipe / "link").symlink_to(recipe / target)
    with pytest.raises(PackageError, match="symbolic link"):
        package_files(recipe)


def test_a_copy_packs_the_same(tmp_path: Path) -> None:
    recipe = _tree(tmp_path / "r", FILES)
    shutil.copytree(recipe, tmp_path / "copy")
    assert create_package(recipe) == create_package(tmp_path / "copy")


def test_the_size_is_known_before_writing(tmp_path: Path) -> None:
    (tmp_path / "card.png").write_bytes(b"x" * 1000)
    items: list[tuple[str, Path | bytes]] = [
        ("mimetype", DECK_MIMETYPE.encode()),
        ("h60/major_arcana/00.png", tmp_path / "card.png"),
        ("café.md", b"a non-ASCII name"),
        ("empty", b""),
    ]
    sizes = [(n, len(s) if isinstance(s, bytes) else s.stat().st_size) for n, s in items]
    assert zip_size(sizes) == len(_zip(items))
    assert zip_size([]) == len(_zip([]))
