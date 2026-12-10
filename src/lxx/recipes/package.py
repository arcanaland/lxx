"""The recipe package: a recipe directory as one byte-reproducible zip (docs/RECIPE.md §10)"""

from __future__ import annotations

import hashlib
import io
import os
import stat
from pathlib import Path
from typing import Final

from lxx.archive import stored_zip

MEDIA_TYPE: Final = "application/vnd.arcana-land.recipe+zip"


class PackageError(Exception):
    """A recipe directory that can't be packaged. The message names no file."""


def entries(directory: Path) -> list[tuple[str, Path]]:
    """Every regular file under `directory` by its relative name, sorted by its UTF-8 bytes

    A path with a component that starts with `.` is outside the recipe and left out.
    """
    found: list[tuple[str, Path]] = []
    for here, dirs, files in os.walk(directory, followlinks=False):
        # A link to a directory is listed among the directories
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if any(Path(here, d).is_symlink() for d in dirs):
            raise PackageError("a recipe holds no symbolic link")
        for name in files:
            if name.startswith("."):
                continue
            path = Path(here, name)
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise PackageError("a recipe holds no symbolic link")
            if not stat.S_ISREG(mode):
                raise PackageError("a recipe holds only regular files and directories")
            found.append((path.relative_to(directory).as_posix(), path))
    return sorted(found, key=lambda item: item[0].encode())


def package(directory: Path) -> bytes:
    """The recipe package's bytes, built in memory. Linting is the caller's to do."""
    out = io.BytesIO()
    stored_zip(entries(directory), out)
    return out.getvalue()


def sha256(directory: Path) -> str:
    return hashlib.sha256(package(directory)).hexdigest()
