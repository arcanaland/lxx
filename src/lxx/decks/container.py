"""A deck's container: the zip of its directory, mimetype first"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from lxx.archive import DECK_MIMETYPE, write_zip, zip_size
from lxx.decks.content import MIMETYPE_ENTRY
from lxx.decks.progress import Progress, Step

_CHUNK: Final = 1 << 20


def write_container(deck: Path, container: Path, progress: Progress) -> str:
    """Zip the deck directory into `container` and return its sha256, as one phase

    Writing and hashing can't share a pass: the zip writer goes back to fill in each entry's
    header once its CRC is known.
    """
    listed = list(_container_entries(deck))
    sizes = [(n, len(s) if isinstance(s, bytes) else s.stat().st_size) for n, s in listed]
    content = sum(size for _, size in sizes)
    total = zip_size(sizes)

    progress(Step("packing", 0, total))
    with container.open("wb") as file:
        write_zip(
            listed,
            file,
            lambda written: progress(Step("packing", total * written // (2 * content), total)),
        )

    digest = hashlib.sha256()
    size, hashed = container.stat().st_size, 0
    with container.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
            hashed += len(chunk)
            progress(Step("packing", total * (size + hashed) // (2 * size), total))
    return digest.hexdigest()


def _container_entries(deck: Path) -> Iterator[tuple[str, Path | bytes]]:
    """`mimetype` first, then every file of the deck by the UTF-8 bytes of its name"""
    yield MIMETYPE_ENTRY, DECK_MIMETYPE.encode("ascii")
    names = sorted(
        (path.relative_to(deck).as_posix() for path in deck.rglob("*") if path.is_file()),
        key=str.encode,
    )
    for name in names:
        yield name, deck / name
