"""Byte-reproducible zip archives

Every entry is stored, not deflated: deflate's output varies across implementations and
versions, and a published hash has to hold on every machine.
"""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import BinaryIO, Final

DECK_MIMETYPE: Final = "application/vnd.arcana-land.tarotdeck+zip"

type Source = Path | bytes

_EPOCH: Final = (1980, 1, 1, 0, 0, 0)
_REGULAR_0644: Final = 0o100644 << 16
_UNIX: Final = 3
_CHUNK: Final = 1 << 20

# The fixed parts of a zip with no extra fields and no comments
_LOCAL_HEADER: Final = 30
_CENTRAL_HEADER: Final = 46
_END_RECORD: Final = 22


def stored_size(entries: Iterable[tuple[str, int]]) -> int:
    """The size of the zip `stored_zip` writes for entries of these names and content sizes

    Exact below zip64's limits of 4 GiB and 65,535 entries.
    """
    total = _END_RECORD
    for name, size in entries:
        named = len(name.encode())
        total += _LOCAL_HEADER + named + size + _CENTRAL_HEADER + named
    return total


def _unreported(written: int) -> None:
    pass


def stored_zip(
    entries: Iterable[tuple[str, Source]],
    out: BinaryIO,
    progress: Callable[[int], None] = _unreported,
) -> None:
    """Write `entries`, in the order given, as a zip to a seekable `out`

    Each entry is stored with a fixed time and mode, no extra field and no comment. `progress`
    is called after each entry with the bytes of content written so far.
    """
    written = 0
    seen: set[str] = set()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, source in entries:
            if name in seen:
                raise ValueError("an entry name repeats")
            seen.add(name)

            info = zipfile.ZipInfo(name, date_time=_EPOCH)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = _UNIX
            info.external_attr = _REGULAR_0644

            if isinstance(source, bytes):
                archive.writestr(info, source)
                written += len(source)
            else:
                info.file_size = source.stat().st_size
                with source.open("rb") as src, archive.open(info, "w") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK)
                written += info.file_size
            progress(written)
