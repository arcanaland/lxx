"""Packing a recipe for publication"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from lxx.hashes import FileSha256
from lxx.recipes.load import load_manifest
from lxx.recipes.package import PackageError, create_package, lands_in_recipe
from lxx.recipes.toml import OUTPUT_DIR


@dataclass(frozen=True, slots=True)
class PackedRecipe:
    path: Path
    size: int
    sha256: FileSha256


def pack_recipe(directory: Path, output: Path | None = None) -> PackedRecipe:
    """Create a recipe package and write it by default to dist/<slug>.zip"""
    name = f"{load_manifest(directory).recipe.slug}.zip"
    if output is None:
        output = Path(OUTPUT_DIR, name)

    if lands_in_recipe(directory, output):
        better = directory / OUTPUT_DIR / name
        raise PackageError(f"that would put the zip inside the recipe. Try -o {better}")

    data = create_package(directory)
    partial = output.with_name(f"{output.name}.part")

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(data)
        os.replace(partial, output)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise PackageError(f"can't write the package: {exc.strerror}") from None

    return PackedRecipe(output, len(data), FileSha256(hashlib.sha256(data).hexdigest()))
