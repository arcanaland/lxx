"""The index of the files in the input directories"""

from __future__ import annotations

import hashlib
import logging
import os
import stat
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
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

type Counter = Callable[[int, int], None]
"""Called with the files read so far and the files to read"""


def _uncounted(done: int, total: int) -> None:
    pass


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


class PixelIndex:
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

    def refresh(
        self, directory: Path, *, jobs: int = 1, progress: Counter = _uncounted
    ) -> RefreshCounts:
        """Bring the index up to date with the real files

        New and changed files are read, decoded and hashed in `jobs` processes. Only this one
        writes to the index.
        """
        directory = resolve(directory)
        known = self._store.entries(directory)
        counts = RefreshCounts()
        seen: set[str] = set()
        to_read: list[Path] = []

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
                to_read.append(path)

            counts.files += 1
            if is_image(path):
                counts.images += 1

        progress(0, len(to_read))
        for done, row in enumerate(_map(read_file, to_read, jobs), 1):
            if row is None:
                counts.unreadable += 1
            else:
                counts.read += 1
                counts.decoded += is_image(row.path)
                self._store.put(row)
            progress(done, len(to_read))

        gone = [path for path in known if path not in seen]
        self._store.drop(gone)
        counts.dropped = len(gone)

        counts.failures = self._store.failures(directory)

        return counts

    # -- reading --------------------------------------------------------------------

    def basenames(self, directory: Path) -> set[str]:
        """The base names of the indexed files"""
        return self._store.basenames(resolve(directory))

    def has(self, pixels: PixelHash, directory: Path) -> bool:
        """Whether an indexed image in a dir has this pixel hash, without decoding it"""
        return bool(self._store.with_pixels(pixels, resolve(directory)))

    def candidates(self, pixels: PixelHash, directory: Path) -> list[str]:
        """The indexed images in a dir with this pixel hash, unchecked: see `first_with`"""
        return self._store.with_pixels(pixels, resolve(directory))

    def forget(self, paths: list[str]) -> None:
        """Drop rows found stale"""
        for path in paths:
            log.debug("evicting stale row %s", path)
        self._store.drop(paths)

    def lookup(self, pixels: PixelHash, directory: Path) -> RGBA | None:
        """Lookup an image by its pixel hash"""
        rgba, stale = first_with(pixels, self.candidates(pixels, directory))
        self.forget(stale)
        return rgba


def first_with(pixels: PixelHash, paths: Iterable[str]) -> tuple[RGBA | None, list[str]]:
    """The first of `paths` whose decoded pixels have this hash, and the stale ones before it

    It touches no index, so a worker process can call it.
    """
    stale: list[str] = []
    for path in paths:
        try:
            # A file replaced by a link since it was indexed is stale
            rgba = None if Path(path).is_symlink() else decode(Path(path))
        except OSError, DecodeError:
            rgba = None

        if rgba is not None and pixel_hash(rgba) == pixels:
            return rgba, stale
        stale.append(path)
    return None, stale


def read_file(path: Path) -> Row | None:
    """A file's row, or None if it can't be read or changed while it was read

    It touches no index, so a worker process can call it.
    """
    try:
        with path.open("rb") as file:
            before = os.fstat(file.fileno())
            data = file.read()
            after = os.fstat(file.fileno())

    except OSError:
        log.debug("can't read %s", path)
        return None

    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        log.debug("%s changed while it was read", path)
        return None

    pixels = failure = None
    if is_image(path):
        try:
            pixels = pixel_hash(decode(data))
        except DecodeError as exc:
            failure = str(exc)
            log.debug("can't decode %s: %s", path, failure)

    return Row(
        path=str(path),
        size=after.st_size,
        mtime_ns=after.st_mtime_ns,
        sha256=hashlib.sha256(data).hexdigest(),
        basename=path.name,
        pixels=pixels,
        failure=failure,
    )


def _map[T, R](function: Callable[[T], R], items: list[T], jobs: int) -> Iterator[R]:
    """`function` over `items`, in order, in `jobs` worker processes, or in this one for 1"""
    if jobs <= 1 or len(items) <= 1:
        yield from map(function, items)
        return
    with ProcessPoolExecutor(max_workers=min(jobs, len(items))) as pool:
        yield from pool.map(function, items)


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
