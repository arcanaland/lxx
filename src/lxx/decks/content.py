"""A deck's content digest"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Final, NewType

CONTENT: Final = "lxx-deck-content/1"
MANIFEST: Final = "deck.toml"
MIMETYPE_ENTRY: Final = "mimetype"

ContentDigest = NewType("ContentDigest", str)
"""A deck's lxx-deck-content/1 digest as lowercase hex"""


class UnhashablePath(ValueError):
    """A path that a line of the digest can't represent"""


def has_unhashable_character(path: str) -> bool:
    """True if a path has a line feed or a space"""
    return "\n" in path or " " in path


def image_path(height: int, asset_path: str) -> str:
    """An image's path in the digest"""
    return f"h{height}/{asset_path}"


def deck_content_digest(
    files: Iterable[tuple[str, str]], images: Iterable[tuple[str, str]]
) -> ContentDigest:
    """Compute the digest over file and images"""
    lines: dict[str, str] = {}

    for path, digest in (*files, *images):
        if has_unhashable_character(path):
            raise UnhashablePath("a path in a deck contains a line feed or a space")

        if path in lines:
            raise UnhashablePath("a path in a deck appears twice")

        lines[path] = digest

    hashed = hashlib.sha256(f"{CONTENT}\n".encode())

    for path in sorted(lines, key=str.encode):
        hashed.update(f"{path} {lines[path]}\n".encode())

    return ContentDigest(hashed.hexdigest())
