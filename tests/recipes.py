"""Helpers for the recipe tests"""

from __future__ import annotations

import functools
import shutil
import tomllib
from enum import StrEnum
from pathlib import Path
from typing import cast

import jsonpatch
import tomli_w

_FIXTURES = Path(__file__).parent / "fixtures" / "recipes"

# JSON Patch operation
type PatchOp = dict[str, object]


def put(path: str, value: object) -> PatchOp:
    return {"op": "add", "path": path, "value": value}


def remove(path: str) -> PatchOp:
    return {"op": "remove", "path": path}


@functools.cache
def _read(directory: Path) -> dict[str, object]:
    return cast(dict[str, object], tomllib.loads((directory / "arcana-build.toml").read_text()))


class RecipeFixture(StrEnum):
    """An example recipe from tests/fixtures"""

    EXAMPLE_TAROT = "example-tarot"
    EXAMPLE_TAROT_MEANINGS = "example-tarot-meanings"
    STANDARD_TAROT = "standard-tarot"
    STANDARD_TAROT_MEANINGS = "standard-tarot-meanings"

    @property
    def directory(self) -> Path:
        return _FIXTURES / self.value

    def data(self, *patches: PatchOp) -> dict[str, object]:
        """A modified arcana-build.toml manifest as a dict"""
        patched = jsonpatch.apply_patch(_read(self.directory), patches)
        return cast(dict[str, object], patched)

    def copy(self, tmp_path: Path, *patches: PatchOp) -> Path:
        """Copy a patched recipe to a tmp dir"""
        directory = tmp_path / self.value
        shutil.copytree(self.directory, directory)

        if patches:
            text = tomli_w.dumps(self.data(*patches))
            (directory / "arcana-build.toml").write_text(text, encoding="utf-8")

        return directory
