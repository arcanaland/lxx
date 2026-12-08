"""Helpers for the recipe tests: invented fixtures, copied and edited in tmp_path"""

from __future__ import annotations

import copy
import json
import shutil
import tomllib
from pathlib import Path
from typing import cast

FIXTURES = Path(__file__).parent / "fixtures" / "recipes"
DECK = FIXTURES / "deck"
FETCHED = FIXTURES / "fetched-text"
SUPPLIED = FIXTURES / "supplied-text"

type Path_ = tuple[str | int, ...]


class _Delete:
    pass


DELETE = _Delete()


def data(fixture: Path) -> dict[str, object]:
    return cast(dict[str, object], tomllib.loads((fixture / "arcana-build.toml").read_text()))


def edit(base: dict[str, object], *changes: tuple[Path_, object]) -> dict[str, object]:
    """A deep copy of `base` with each (key path, value) set, or deleted with DELETE.
    Setting the index one past an array's end appends."""
    out = copy.deepcopy(base)
    for path, value in changes:
        node: object = out
        for part in path[:-1]:
            if isinstance(node, dict):
                node = cast(dict[str | int, object], node).setdefault(part, {})
            else:
                assert isinstance(node, list) and isinstance(part, int)
                node = cast(list[object], node)[part]
        last = path[-1]
        if isinstance(node, dict):
            table = cast(dict[str | int, object], node)
            if isinstance(value, _Delete):
                del table[last]
            else:
                table[last] = value
        else:
            assert isinstance(node, list) and isinstance(last, int)
            array = cast(list[object], node)
            if isinstance(value, _Delete):
                del array[last]
            elif last == len(array):
                array.append(value)
            else:
                array[last] = value
    return out


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)  # a TOML basic string
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in cast(list[object], value)) + "]"
    assert isinstance(value, dict)
    table = cast(dict[str, object], value)
    return "{" + ", ".join(f"{_value(k)} = {_value(v)}" for k, v in table.items()) + "}"


def dumps(data: dict[str, object]) -> str:
    """TOML with every table inline: enough for tests, and round-trips through tomllib."""
    return "".join(f"{_value(key)} = {_value(value)}\n" for key, value in data.items())


def recipe(tmp_path: Path, fixture: Path, *changes: tuple[Path_, object]) -> Path:
    """A copy of `fixture` in tmp_path, with arcana-build.toml edited."""
    directory = tmp_path / fixture.name
    shutil.copytree(fixture, directory)
    if changes:
        text = dumps(edit(data(fixture), *changes))
        (directory / "arcana-build.toml").write_text(text, encoding="utf-8")
    return directory
