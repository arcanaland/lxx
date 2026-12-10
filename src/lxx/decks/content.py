"""A deck's content digest: its files' bytes and its images' pixels before encoding

Two builds of one recipe agree on it whatever encoding or encoder wrote the images, so a deck
recipe checks it in place of its package file's hash.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Final, NewType

CONTENT: Final = "lxx-deck-content/1"
MANIFEST: Final = "deck.toml"
MIMETYPE_ENTRY: Final = "mimetype"

ContentDigest = NewType("ContentDigest", str)
"""A deck's lxx-deck-content/1 digest, lowercase hex"""


class UnhashablePath(ValueError):
    """A path that a line of the digest can't hold"""


def has_unhashable_character(path: str) -> bool:
    """True if a path holds a line feed or a space, which would blur the line it's on"""
    return "\n" in path or " " in path


def image_path(height: int, asset_path: str) -> str:
    """An image's path in the digest: its raster root and asset path, with no extension"""
    return f"h{height}/{asset_path}"


def deck_content_digest(
    files: Iterable[tuple[str, str]], images: Iterable[tuple[str, str]]
) -> ContentDigest:
    """The digest over each file's (path, sha256) and each image's (path, pixel hash)

    `mimetype` is never passed: every deck holds the same one.
    """
    lines: dict[str, str] = {}
    for path, digest in (*files, *images):
        if has_unhashable_character(path):
            raise UnhashablePath("a path in a deck holds a line feed or a space")
        if path in lines:
            raise UnhashablePath("a path in a deck appears twice")
        lines[path] = digest

    hashed = hashlib.sha256(f"{CONTENT}\n".encode())
    for path in sorted(lines, key=str.encode):
        hashed.update(f"{path} {lines[path]}\n".encode())
    return ContentDigest(hashed.hexdigest())
