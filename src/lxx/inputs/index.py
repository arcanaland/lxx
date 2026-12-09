"""Build-local inputs: the input directory and its index (docs/RECIPE.md §4.3)

The builder keeps its own files under `$LXX_INPUT_DIR`, in nested directories. lxx indexes
them in a cache it never commits: for every regular file its sha256 and base name, and for
every image its lxx-pixels/1 hash or why it couldn't be decoded. An unchanged file is never read
twice.

Archives are ordinary files and are never opened, and symlinks are never followed.

**No file path leaves this package.** A lookup returns pixels, and errors name no file. Paths
appear only in debug logging, which is off by default.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import stat
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Self

from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA, DecodeError, decode, is_image

log = logging.getLogger(__name__)

ROOT_VARIABLE: Final = "LXX_INPUT_DIR"

# The index is a cache. A new schema drops it and rebuilds it rather than migrating it.
_SCHEMA: Final = 1
_TABLES: Final = """
CREATE TABLE files (
    path     TEXT PRIMARY KEY,  -- absolute
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256   TEXT NOT NULL,
    basename TEXT NOT NULL,
    -- For images only: the lxx-pixels/1 hash, or why it failed. Both NULL for other files.
    pixels   TEXT,
    failure  TEXT
);
CREATE INDEX files_pixels ON files (pixels);
CREATE INDEX files_sha256 ON files (sha256);
"""


class InputError(Exception):
    """A build-local input that can't be found or read. The message names no file."""


def root(env: Mapping[str, str] | None = None) -> Path:
    """The input directory, `$LXX_INPUT_DIR`. It has no default."""
    value = (os.environ if env is None else env).get(ROOT_VARIABLE, "")
    if not value:
        raise InputError(
            f"{ROOT_VARIABLE} isn't set: set it to the directory that holds your build-local "
            "inputs"
        )
    return Path(value)


def default_index_path(env: Mapping[str, str] | None = None) -> Path:
    """`$XDG_CACHE_HOME/lxx/index.sqlite`, or `~/.cache/lxx/index.sqlite`"""
    cache = (os.environ if env is None else env).get("XDG_CACHE_HOME", "")
    base = Path(cache) if cache and Path(cache).is_absolute() else Path.home() / ".cache"
    return base / "lxx" / "index.sqlite"


def _resolve(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()
    if not resolved.is_dir():
        raise InputError(f"the input directory given by {ROOT_VARIABLE} isn't a directory")
    return resolved


def _under(directory: Path) -> tuple[str, str]:
    """A range of indexed paths that are inside `directory`: `/` sorts just before `0`"""
    prefix = str(directory).rstrip("/")
    return prefix + "/", prefix + "0"


@dataclass(slots=True)
class Scan:
    """What a refresh found, in counts only"""

    files: int = 0
    images: int = 0
    failures: int = 0
    read: int = 0
    decoded: int = 0
    dropped: int = 0
    unreadable: int = 0


class Index:
    """The index of files under one or more input directories, in SQLite"""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode = WAL")
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version != _SCHEMA:
            with self._db:
                self._db.execute("DROP TABLE IF EXISTS files")
                self._db.executescript(_TABLES)
                self._db.execute(f"PRAGMA user_version = {_SCHEMA}")

    @classmethod
    def open(cls, path: Path | None = None) -> Self:
        return cls(default_index_path() if path is None else path)

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    # -- refreshing -----------------------------------------------------------------

    def refresh(self, directory: Path) -> Scan:
        """Bring the index up to date with the files under `directory`"""
        directory = _resolve(directory)
        low, high = _under(directory)
        known = {
            path: (size, mtime_ns)
            for path, size, mtime_ns in self._db.execute(
                "SELECT path, size, mtime_ns FROM files WHERE path >= ? AND path < ?",
                (low, high),
            )
        }
        scan = Scan()
        seen: set[str] = set()
        for path in _walk(directory, scan):
            key = str(path)
            seen.add(key)
            try:
                status = path.lstat()
            except OSError:
                log.debug("can't stat %s", path)
                scan.unreadable += 1
                continue
            if known.get(key) != (status.st_size, status.st_mtime_ns):
                self._read(path, scan)
            scan.files += 1
            if is_image(path):
                scan.images += 1
        gone = [path for path in known if path not in seen]
        with self._db:
            self._db.executemany("DELETE FROM files WHERE path = ?", [(p,) for p in gone])
        scan.dropped = len(gone)
        (scan.failures,) = self._db.execute(
            "SELECT count(*) FROM files WHERE path >= ? AND path < ? AND failure IS NOT NULL",
            (low, high),
        ).fetchone()
        return scan

    def _read(self, path: Path, scan: Scan) -> None:
        try:
            with path.open("rb") as file:
                before = os.fstat(file.fileno())
                data = file.read()
                after = os.fstat(file.fileno())
        except OSError:
            log.debug("can't read %s", path)
            scan.unreadable += 1
            return
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            log.debug("%s changed while it was read", path)
            scan.unreadable += 1
            return
        scan.read += 1
        pixels = failure = None
        if is_image(path):
            scan.decoded += 1
            try:
                pixels = pixel_hash(decode(data))
            except DecodeError as exc:
                failure = str(exc)
                log.debug("can't decode %s: %s", path, failure)
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(path),
                    after.st_size,
                    after.st_mtime_ns,
                    hashlib.sha256(data).hexdigest(),
                    path.name,
                    pixels,
                    failure,
                ),
            )

    # -- reading --------------------------------------------------------------------

    def basenames(self, directory: Path) -> set[str]:
        """The base names of the indexed files under `directory`"""
        low, high = _under(_resolve(directory))
        rows = self._db.execute(
            "SELECT DISTINCT basename FROM files WHERE path >= ? AND path < ?", (low, high)
        )
        return {name for (name,) in rows}

    def lookup(self, pixels: str, directory: Path) -> RGBA | None:
        """An indexed image under `directory` whose lxx-pixels/1 hash is `pixels`, decoded

        Each candidate is decoded and hashed again. One that has changed, gone or become a link
        since it was indexed is evicted. None means no indexed file has those pixels now: a
        caller that expects one should refresh and look again.
        """
        low, high = _under(_resolve(directory))
        rows = self._db.execute(
            "SELECT path FROM files WHERE pixels = ? AND path >= ? AND path < ? ORDER BY path",
            (pixels, low, high),
        )
        for path in [Path(path) for (path,) in rows]:
            try:
                # A file replaced by a link since it was indexed is stale: links aren't followed
                rgba = None if path.is_symlink() else decode(path)
            except OSError, DecodeError:
                rgba = None
            if rgba is not None and pixel_hash(rgba) == pixels:
                return rgba
            log.debug("evicting stale row %s", path)
            with self._db:
                self._db.execute("DELETE FROM files WHERE path = ?", (str(path),))
        return None


def _walk(directory: Path, scan: Scan) -> Iterator[Path]:
    """Every regular file under `directory`, in nested directories, without following links"""
    try:
        entries = list(os.scandir(directory))
    except OSError:
        log.debug("can't list %s", directory)
        scan.unreadable += 1
        return
    for entry in sorted(entries, key=lambda e: e.name):
        try:
            mode = entry.stat(follow_symlinks=False).st_mode
        except OSError:
            log.debug("can't stat %s", entry.path)
            scan.unreadable += 1
            continue
        if stat.S_ISDIR(mode):
            yield from _walk(Path(entry.path), scan)
        elif stat.S_ISREG(mode):
            yield Path(entry.path)
