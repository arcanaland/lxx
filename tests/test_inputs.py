"""The input directory, its index and finding cards, over drawn trees in tmp_path"""

from __future__ import annotations

import io
import logging
import os
import sqlite3
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from images import drawn, encode, image, png, write

from lxx.decks.find import CardNotFound, find_cards
from lxx.images.bindings import pixel_hash
from lxx.inputs.directory import InputError, root
from lxx.inputs.index import PixelIndex, RefreshCounts
from lxx.inputs.store import SCHEMA, default_index_path, schema_version
from lxx.recipes.cards import CardList


@pytest.fixture
def index(tmp_path: Path) -> Iterator[PixelIndex]:
    # Outside the input directory, so the index never indexes itself
    with PixelIndex(tmp_path / "cache" / "lxx" / "index.sqlite") as opened:
        yield opened


@pytest.fixture
def inputs(tmp_path: Path) -> Path:
    """Loose images, nested directories, a non-image, a broken image and a zip holding one"""
    base = tmp_path / "inputs"
    write(base / "one.png", png(drawn(seed=1)))
    write(base / "deck" / "two.PNG", png(drawn(seed=2)))
    write(
        base / "deck" / "backs" / "three.webp",
        encode(image(drawn(seed=3)), "WEBP", lossless=True, exact=True),
    )
    write(base / "notes.txt", b"not an image")
    write(base / "broken.jpg", b"not a jpeg either")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("four.png", png(drawn(seed=4)))
    write(base / "bundle.zip", archive.getvalue())
    return base


def card_list(*seeds: int) -> CardList:
    return CardList.model_validate(
        {
            "card": [
                {"ref": f"major_arcana.{seed:02d}", "pixels": pixel_hash(drawn(seed=seed))}
                for seed in seeds
            ]
        }
    )


# --- the root ----------------------------------------------------------------------


@pytest.mark.parametrize("env", [{}, {"LXX_INPUT_DIR": ""}])
def test_the_root_has_no_default(env: dict[str, str]) -> None:
    with pytest.raises(InputError, match=r"pass --input-dir or set \$LXX_INPUT_DIR"):
        root(env)


def test_the_root_is_the_variable() -> None:
    assert root({"LXX_INPUT_DIR": "/somewhere"}) == Path("/somewhere")


def test_the_index_lives_in_the_cache(tmp_path: Path) -> None:
    assert default_index_path({"XDG_CACHE_HOME": str(tmp_path)}) == (
        tmp_path / "lxx" / "index.sqlite"
    )
    fallback = default_index_path({"XDG_CACHE_HOME": "relative"})
    assert fallback == Path.home() / ".cache" / "lxx" / "index.sqlite"


# --- the index ---------------------------------------------------------------------


def test_a_scan_counts_files_and_images(index: PixelIndex, inputs: Path) -> None:
    scan = index.refresh(inputs)
    assert (scan.files, scan.images, scan.failures) == (6, 4, 1)
    assert (scan.read, scan.decoded, scan.dropped) == (6, 4, 0)


def test_a_scan_in_worker_processes_indexes_the_same(tmp_path: Path, inputs: Path) -> None:
    def scan(jobs: int) -> tuple[RefreshCounts, list[tuple[int, int]], set[str], list[bool]]:
        calls: list[tuple[int, int]] = []
        with PixelIndex(tmp_path / f"jobs-{jobs}" / "index.sqlite") as fresh:
            counts = fresh.refresh(
                inputs, jobs=jobs, progress=lambda done, total: calls.append((done, total))
            )
            found = [fresh.has(pixel_hash(drawn(seed=seed)), inputs) for seed in range(1, 5)]
            return counts, calls, fresh.basenames(inputs), found

    inline, workers = scan(1), scan(3)
    assert inline == workers
    counts, calls, _, found = workers
    assert counts.read == 6
    assert found == [True, True, True, False]
    assert calls == [(n, 6) for n in range(7)]


def test_the_zip_is_never_opened(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    with pytest.raises(CardNotFound):
        find_cards(card_list(4), inputs, index)
    assert "bundle.zip" in index.basenames(inputs)


def test_an_unchanged_file_is_never_read_twice(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    scan = index.refresh(inputs)
    assert (scan.files, scan.read, scan.decoded) == (6, 0, 0)


def test_a_touched_file_is_read_again(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    touched = inputs / "deck" / "two.PNG"
    status = touched.stat()
    os.utime(touched, ns=(status.st_atime_ns, status.st_mtime_ns + 1_000_000_000))
    scan = index.refresh(inputs)
    assert (scan.read, scan.decoded) == (1, 1)


def test_a_deleted_file_is_dropped(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    (inputs / "one.png").unlink()
    scan = index.refresh(inputs)
    assert (scan.files, scan.dropped, scan.read) == (5, 1, 0)
    assert "one.png" not in index.basenames(inputs)


def test_symlinks_are_not_followed(index: PixelIndex, inputs: Path, tmp_path: Path) -> None:
    outside = write(tmp_path / "elsewhere" / "five.png", png(drawn(seed=5)))
    (inputs / "linked.png").symlink_to(outside)
    (inputs / "linked-dir").symlink_to(outside.parent, target_is_directory=True)
    scan = index.refresh(inputs)
    assert scan.files == 6
    with pytest.raises(CardNotFound):
        find_cards(card_list(5), inputs, index)


def test_basenames(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    assert index.basenames(inputs) == {
        "one.png",
        "two.PNG",
        "three.webp",
        "notes.txt",
        "broken.jpg",
        "bundle.zip",
    }
    assert index.basenames(inputs / "deck") == {"two.PNG", "three.webp"}


def test_a_new_schema_rebuilds_the_index(tmp_path: Path, inputs: Path) -> None:
    where = tmp_path / "cache" / "index.sqlite"
    with PixelIndex(where) as first:
        first.refresh(inputs)
    db = sqlite3.connect(where)
    db.execute("PRAGMA user_version = 999")
    db.close()
    with PixelIndex(where) as second:
        assert second.refresh(inputs).read == 6


def test_a_rebuild_drops_tables_the_schema_no_longer_has(tmp_path: Path) -> None:
    where = tmp_path / "cache" / "index.sqlite"
    where.parent.mkdir(parents=True)
    db = sqlite3.connect(where)
    db.execute("CREATE TABLE retired (x)")
    db.close()
    PixelIndex(where).close()
    db = sqlite3.connect(where)
    tables = {
        name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
    }
    (version,) = db.execute("PRAGMA user_version").fetchone()
    db.close()
    assert tables == {"files"}
    assert version == schema_version(SCHEMA)


def test_the_schema_version_follows_the_schema_text() -> None:
    assert schema_version(SCHEMA + "\n-- a comment\n") != schema_version(SCHEMA)
    assert 0 < schema_version(SCHEMA) < 2**31


# --- finding cards -----------------------------------------------------------------


def test_cards_are_found_by_their_pixels(index: PixelIndex, inputs: Path) -> None:
    found = find_cards(card_list(3, 1, 2), inputs, index)
    assert [f.entry.label for f in found] == [
        "card major_arcana.03",
        "card major_arcana.01",
        "card major_arcana.02",
    ]
    assert [pixel_hash(f.rgba) for f in found] == [f.entry.pixels for f in found]


def test_backs_are_found_like_cards(index: PixelIndex, inputs: Path) -> None:
    both = CardList.model_validate(
        {
            "card": [{"ref": "major_arcana.00", "pixels": pixel_hash(drawn(seed=1))}],
            "back": [{"design": "classic", "pixels": pixel_hash(drawn(seed=3))}],
        }
    )
    found = find_cards(both, inputs, index)
    assert [f.entry.label for f in found] == ["card major_arcana.00", "back classic"]
    assert [pixel_hash(f.rgba) for f in found] == [f.entry.pixels for f in found]


def test_a_moved_file_is_found_after_one_rescan(
    index: PixelIndex, inputs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index.refresh(inputs)
    moved = inputs / "deeper" / "still" / "one.png"
    moved.parent.mkdir(parents=True)
    (inputs / "one.png").rename(moved)
    (inputs / "deck" / "two.PNG").rename(inputs / "two-moved.png")

    refreshes = []
    real = PixelIndex.refresh

    def counted(self: PixelIndex, directory: Path) -> RefreshCounts:
        refreshes.append(directory)
        return real(self, directory)

    monkeypatch.setattr(PixelIndex, "refresh", counted)
    found = find_cards(card_list(1, 2, 3), inputs, index)
    assert [pixel_hash(f.rgba) for f in found] == [f.entry.pixels for f in found]
    assert len(refreshes) == 1


def test_an_empty_index_is_filled(index: PixelIndex, inputs: Path) -> None:
    assert len(find_cards(card_list(1), inputs, index)) == 1


def test_a_changed_file_is_evicted(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    changed = inputs / "one.png"
    status = changed.stat()
    changed.write_bytes(png(drawn(seed=9)))
    os.utime(changed, ns=(status.st_atime_ns, status.st_mtime_ns))  # fool the cheap check
    with pytest.raises(CardNotFound):
        find_cards(card_list(1), inputs, index)
    assert len(find_cards(card_list(9), inputs, index)) == 1


def test_files_outside_the_directory_are_not_used(index: PixelIndex, inputs: Path) -> None:
    index.refresh(inputs)
    with pytest.raises(CardNotFound):
        find_cards(card_list(1), inputs / "deck", index)


def test_identical_pixels_in_two_files(index: PixelIndex, inputs: Path) -> None:
    write(inputs / "copy" / "one-again.png", png(drawn(seed=1), compress_level=0))
    found = find_cards(card_list(1), inputs, index)
    assert pixel_hash(found[0].rgba) == found[0].entry.pixels


def test_a_missing_card_names_its_identity_and_no_file(
    index: PixelIndex, inputs: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    cards = card_list(1, 42)
    with pytest.raises(CardNotFound) as exc:
        find_cards(cards, inputs, index)
    message = str(exc.value)
    assert "card major_arcana.42" in message
    assert pixel_hash(drawn(seed=42)) in message
    assert "major_arcana.01" not in message
    for part in tmp_path.parts[1:]:
        assert part not in message
    for name in index.basenames(inputs):
        assert name not in message
    assert str(tmp_path) not in caplog.text


def test_finding_needs_a_directory(index: PixelIndex, tmp_path: Path) -> None:
    with pytest.raises(InputError) as exc:
        find_cards(card_list(1), tmp_path / "nowhere", index)
    assert str(tmp_path) not in str(exc.value)
