"""The index's SQLite file"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path
from types import TracebackType
from typing import Final, Self

from lxx.images.hashes import PixelHash

SCHEMA: Final = resources.files("lxx.inputs").joinpath("schema.sql").read_text(encoding="utf-8")


def schema_version(schema: str) -> int:
    # we'll hash the .sql file as its version
    digest = hashlib.sha256(schema.encode()).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFF_FFFF or 1


def cache_dir(env: Mapping[str, str] | None = None) -> Path:
    """lxx's directory under $XDG_CACHE_HOME"""
    cache = (os.environ if env is None else env).get("XDG_CACHE_HOME", "")
    base = Path(cache) if cache and Path(cache).is_absolute() else Path.home() / ".cache"

    return base / "lxx"


def default_index_path(env: Mapping[str, str] | None = None) -> Path:
    return cache_dir(env) / "index.sqlite"


def _under(directory: Path) -> tuple[str, str]:
    """A range of stored paths that are inside `directory`: `/` sorts just before `0`"""
    prefix = str(directory).rstrip("/")
    return prefix + "/", prefix + "0"


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True, slots=True)
class Row:
    """One indexed file"""

    path: str
    size: int
    mtime_ns: int
    sha256: str
    basename: str
    pixels: PixelHash | None
    failure: str | None
    """For images only: why the image couldn't be decoded"""


class Store:
    """The SQLite file behind an index."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode = WAL")
        version = schema_version(SCHEMA)

        if self._db.execute("PRAGMA user_version").fetchone()[0] != version:
            self._rebuild(version)

    def _rebuild(self, version: int) -> None:
        """Drop every table and create the current ones"""
        rows = self._db.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
        tables = [name for (name,) in rows]
        drops = "".join(f"DROP TABLE {_quoted(name)};\n" for name in tables)
        self._db.executescript(
            f"BEGIN;\n{drops}{SCHEMA}\nPRAGMA user_version = {version};\nCOMMIT;"
        )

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

    # -- writing --------------------------------------------------------------------

    def put(self, row: Row) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO files"
                " (path, size, mtime_ns, sha256, basename, pixels, failure)"
                " VALUES (:path, :size, :mtime_ns, :sha256, :basename, :pixels, :failure)",
                asdict(row),
            )

    def drop(self, paths: Iterable[str]) -> None:
        """Remove files from the cache"""
        with self._db:
            self._db.executemany("DELETE FROM files WHERE path = ?", [(p,) for p in paths])

    def entries(self, directory: Path) -> dict[str, tuple[int, int]]:
        """Files in a directory we know about"""
        rows = self._db.execute(
            "SELECT path, size, mtime_ns FROM files WHERE path >= ? AND path < ?",
            _under(directory),
        )
        return {path: (size, mtime_ns) for path, size, mtime_ns in rows}

    def failures(self, directory: Path) -> int:
        """How many images in directory couldn't be decoded"""
        (count,) = self._db.execute(
            "SELECT count(*) FROM files WHERE path >= ? AND path < ? AND failure IS NOT NULL",
            _under(directory),
        ).fetchone()
        return int(count)

    def basenames(self, directory: Path) -> set[str]:
        rows = self._db.execute(
            "SELECT DISTINCT basename FROM files WHERE path >= ? AND path < ?",
            _under(directory),
        )
        return {name for (name,) in rows}

    def with_pixels(self, pixels: PixelHash, directory: Path) -> list[str]:
        """The images in a dir whose hash matches"""
        rows = self._db.execute(
            "SELECT path FROM files WHERE pixels = ? AND path >= ? AND path < ? ORDER BY path",
            (pixels, *_under(directory)),
        )
        return [path for (path,) in rows]
