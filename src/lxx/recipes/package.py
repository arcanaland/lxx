"""The recipe package"""

from __future__ import annotations

import hashlib
import io
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Final

from lxx.archive import write_zip
from lxx.hashes import FileSha256
from lxx.recipes.toml import Finding, is_recipe_path

MEDIA_TYPE: Final = "application/vnd.arcana-land.recipe+zip"


class PackageError(Exception):
    """Problem packaging the recipe."""


type PackageFile = tuple[str, Path]
"""A file's name in the package, and where it is"""


def scan_package(directory: Path) -> tuple[list[PackageFile], list[Finding]]:
    """The files a package holds, and the entries under the directory that it can't"""
    files: list[PackageFile] = []
    refused: list[Finding] = []

    for here, dirs, names in os.walk(directory, followlinks=False):
        root = PurePosixPath(Path(here).relative_to(directory).as_posix())
        dirs[:] = [d for d in dirs if is_recipe_path(root / d)]
        links = [d for d in dirs if Path(here, d).is_symlink()]

        for name in (*links, *names):
            if not is_recipe_path(root / name):
                continue

            path = Path(here, name)
            entry = str(root / name)
            mode = path.lstat().st_mode

            if stat.S_ISLNK(mode):
                refused.append(Finding("error", entry, "-", "no symbolic links allowed"))
            elif not stat.S_ISREG(mode):
                message = "only regular files and directories allowed"
                refused.append(Finding("error", entry, "-", message))
            else:
                files.append((entry, path))

    files.sort(key=lambda item: item[0].encode())
    refused.sort(key=lambda finding: finding.file)
    return files, refused


def package_files(directory: Path) -> list[PackageFile]:
    """The files a package holds, in order, or an error if there's an entry it can't"""
    files, refused = scan_package(directory)

    if refused:
        raise PackageError(refused[0].message)

    return files


def lands_in_recipe(directory: Path, output: Path) -> bool:
    """Whether a file or directory written at `output` would become part of the recipe"""
    try:
        inside = output.resolve().relative_to(directory.resolve())
    except ValueError:
        return False

    return is_recipe_path(PurePosixPath(inside.as_posix()))


def create_package(directory: Path) -> bytes:
    """Create a package from a recipe dir."""
    out = io.BytesIO()
    write_zip(package_files(directory), out)
    return out.getvalue()


def sha256(directory: Path) -> FileSha256:
    return FileSha256(hashlib.sha256(create_package(directory)).hexdigest())
