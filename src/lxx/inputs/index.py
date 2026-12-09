"""The index of the files in the input directories"""

from __future__ import annotations

import hashlib
import logging
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Self

from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA, DecodeError, decode, is_image
from lxx.images.hashes import PixelHash
from lxx.inputs.directory import resolve
from lxx.inputs.store import Row, Store, default_index_path

log = logging.getLogger(__name__)


@dataclass(slots=True)
class RefreshCounts:
    """Result of a file scan"""

    files: int = 0
    images: int = 0
    failures: int = 0
    read: int = 0
    decoded: int = 0
    dropped: int = 0
    unreadable: int = 0


class Index:
    """The index of files in the input directories"""

    def __init__(self, path: Path) -> None:
        self._store = Store(path)

    @classmethod
    def open(cls, path: Path | None = None) -> Self:
        return cls(default_index_path() if path is None else path)

    def close(self) -> None:
        self._store.close()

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

    def refresh(self, directory: Path) -> RefreshCounts:
        """Bring the index up to date with the real files"""
        directory = resolve(directory)
        known = self._store.entries(directory)
        counts = RefreshCounts()
        seen: set[str] = set()

        for path in _walk(directory, counts):
            key = str(path)
            seen.add(key)
            try:
                status = path.lstat()
            except OSError:
                log.debug("can't stat %s", path)
                counts.unreadable += 1
                continue

            if known.get(key) != (status.st_size, status.st_mtime_ns):
                self._read(path, counts)

            counts.files += 1
            if is_image(path):
                counts.images += 1

        gone = [path for path in known if path not in seen]
        self._store.drop(gone)
        counts.dropped = len(gone)

        counts.failures = self._store.failures(directory)

        return counts

    def _read(self, path: Path, counts: RefreshCounts) -> None:
        try:
            with path.open("rb") as file:
                before = os.fstat(file.fileno())
                data = file.read()
                after = os.fstat(file.fileno())

        except OSError:
            log.debug("can't read %s", path)
            counts.unreadable += 1
            return

        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            log.debug("%s changed while it was read", path)
            counts.unreadable += 1
            return

        counts.read += 1
        pixels = failure = None

        if is_image(path):
            counts.decoded += 1
            try:
                pixels = pixel_hash(decode(data))
            except DecodeError as exc:
                failure = str(exc)
                log.debug("can't decode %s: %s", path, failure)

        self._store.put(
            Row(
                path=str(path),
                size=after.st_size,
                mtime_ns=after.st_mtime_ns,
                sha256=hashlib.sha256(data).hexdigest(),
                basename=path.name,
                pixels=pixels,
                failure=failure,
            )
        )

    # -- reading --------------------------------------------------------------------

    def basenames(self, directory: Path) -> set[str]:
        """The base names of the indexed files"""
        return self._store.basenames(resolve(directory))

    def has(self, pixels: PixelHash, directory: Path) -> bool:
        """Whether an indexed image in a dir has this pixel hash, without decoding it"""
        return bool(self._store.with_pixels(pixels, resolve(directory)))

    def lookup(self, pixels: PixelHash, directory: Path) -> RGBA | None:
        """Lookup an image by its pixel hash"""
        for path in map(Path, self._store.with_pixels(pixels, resolve(directory))):
            try:
                # A file replaced by a link since it was indexed is stale
                rgba = None if path.is_symlink() else decode(path)
            except OSError, DecodeError:
                rgba = None

            if rgba is not None and pixel_hash(rgba) == pixels:
                return rgba

            log.debug("evicting stale row %s", path)
            self._store.drop([str(path)])
        return None


def _walk(directory: Path, counts: RefreshCounts) -> Iterator[Path]:
    """Visit every file in a dir"""
    try:
        entries = list(os.scandir(directory))
    except OSError:
        log.debug("can't list %s", directory)
        counts.unreadable += 1
        return

    for entry in sorted(entries, key=lambda e: e.name):
        try:
            mode = entry.stat(follow_symlinks=False).st_mode
        except OSError:
            log.debug("can't stat %s", entry.path)
            counts.unreadable += 1
            continue

        if stat.S_ISDIR(mode):
            yield from _walk(Path(entry.path), counts)

        elif stat.S_ISREG(mode):
            yield Path(entry.path)
