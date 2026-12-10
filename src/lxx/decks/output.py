"""Where a deck build writes: a staging directory, then the output directory"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from lxx.inputs.store import cache_dir


@contextmanager
def staging_dir() -> Generator[Path]:
    """A new directory under lxx's cache, removed with everything in it on exit"""
    (cache := cache_dir() / "build").mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="lxx-build-", dir=cache))
    try:
        yield staging
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def publish_outputs(built: tuple[Path, ...], out: Path) -> list[Path]:
    """Move the outputs into `out`, all of them before any earlier one is replaced

    Across filesystems a move is a copy, which can fail partway: `out`'s earlier outputs are
    untouched until every new one is there.
    """
    landing = Path(tempfile.mkdtemp(prefix=".lxx-build-", dir=out))
    try:
        for path in built:
            shutil.move(path, landing / path.name)
        finals = [out / path.name for path in built]
        for final in finals:
            _replace(landing / final.name, final)
        return finals
    finally:
        shutil.rmtree(landing, ignore_errors=True)


def _replace(built: Path, final: Path) -> None:
    if final.is_dir() and not final.is_symlink():
        shutil.rmtree(final)
    elif final.exists() or final.is_symlink():
        final.unlink()
    os.replace(built, final)
