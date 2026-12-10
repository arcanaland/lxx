"""The recipe package"""

from __future__ import annotations

import hashlib
import io
import os
import stat
from pathlib import Path
from typing import Final

from lxx.archive import write_zip
from lxx.hashes import FileSha256

MEDIA_TYPE: Final = "application/vnd.arcana-land.recipe+zip"


class PackageError(Exception):
    """Problem packaging the recipe."""


def package_files(directory: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []

    for here, dirs, files in os.walk(directory, followlinks=False):
        # no dots or symlinks
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if any(Path(here, d).is_symlink() for d in dirs):
            raise PackageError("no symbolic links allowed")

        for name in files:
            if name.startswith("."):
                continue

            path = Path(here, name)
            mode = path.lstat().st_mode

            if stat.S_ISLNK(mode):
                raise PackageError("no symbolic links allowed")

            if not stat.S_ISREG(mode):
                raise PackageError("only regular files and directories allowed")

            found.append((path.relative_to(directory).as_posix(), path))

    return sorted(found, key=lambda item: item[0].encode())


def create_package(directory: Path) -> bytes:
    """Create a package from a recipe dir."""
    out = io.BytesIO()
    write_zip(package_files(directory), out)
    return out.getvalue()


def sha256(directory: Path) -> FileSha256:
    return FileSha256(hashlib.sha256(create_package(directory)).hexdigest())
