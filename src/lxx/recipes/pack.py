"""`lxx recipe pack`: the recipe zip, byte for byte as ADR-007 rule 4 has it

Every entry goes through an explicit ZipInfo. ZipFile.write would read the
file's own mtime and mode, and two checkouts would disagree on the hash.
"""

from __future__ import annotations

import hashlib
import io
import os
import zipfile
from dataclasses import dataclass
from pathlib import Path

from lxx.recipes.lint import failed, lint
from lxx.recipes.load import Member, load, members
from lxx.recipes.model import Finding

EPOCH = (1980, 1, 1, 0, 0, 0)
MODE = 0o100644  # a regular file, rw-r--r--
UNIX = 3


@dataclass(frozen=True, slots=True)
class Packed:
    path: Path
    size: int
    sha256: str


class PackRefused(Exception):
    def __init__(self, message: str, findings: list[Finding] | None = None) -> None:
        super().__init__(message)
        self.findings = findings or []


def archive(files: list[Member]) -> bytes:
    """The zip of `files`, already filtered and sorted by `members`."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as zf:
        for member in files:
            info = zipfile.ZipInfo(member.rel, date_time=EPOCH)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = MODE << 16
            info.create_system = UNIX
            zf.writestr(info, member.path.read_bytes())
    return buffer.getvalue()


def default_output(directory: Path) -> Path:
    """dist/recipes/<slug>.zip under the current directory. No version: that's reliquary's."""
    return Path("dist") / "recipes" / f"{load(directory).recipe.recipe.slug}.zip"


def pack(directory: Path, output: Path | None = None) -> tuple[Packed, list[Finding]]:
    """Lint, then write the zip. Refuses on any lint error, writing nothing."""
    findings = lint(directory)
    if failed(findings):
        raise PackRefused("lint found errors; nothing written", findings)

    output = output or default_output(directory)
    if output.resolve().is_relative_to(directory.resolve()):
        raise PackRefused(
            "the output is inside the recipe directory, and the next pack would include it. "
            "Pass -o with a path outside it",
            findings,
        )

    files, problems = members(directory)
    assert not problems, "lint passed, so the directory holds no symlink"
    data = archive(files)

    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part")
    partial.write_bytes(data)
    os.replace(partial, output)
    return Packed(output, len(data), hashlib.sha256(data).hexdigest()), findings
