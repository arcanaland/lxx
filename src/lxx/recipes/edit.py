"""Editing a card list in place, keeping its author's comments and layout"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT, Comment, InlineTable, Table, Whitespace

from lxx.images.geometry import Box
from lxx.recipes.cards import BackEntry, CardEntry, CardList, parse

type EntryName = tuple[str, str]
"""An entry's kind and name, as its `identity` gives them"""

_NAME_FIELDS: Final = {entry.kind: entry.name_field for entry in (CardEntry, BackEntry)}


class EditError(Exception):
    """A card list that can't be edited. Nothing was written."""


def write_corners(
    path: Path, original: bytes, radius: float, masks: Mapping[EntryName, Box]
) -> None:
    """Set a card list's corner radius and masks, unless it changed since `original` was read"""
    edited = set_corners(original.decode("utf-8"), radius, masks).encode("utf-8")
    # A card list may be a link to the author's file
    path = path.resolve()
    if path.read_bytes() != original:
        raise EditError("the card list changed while its corners were being fitted")

    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".lxx-")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(edited)
        shutil.copymode(path, temporary)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def set_corners(text: str, radius: float, masks: Mapping[EntryName, Box]) -> str:
    """A card list's text with the corner radius and these entries' masks set

    The radius goes in `[defaults]`, and those entries' own corner_radius goes. But if that
    would round an entry that isn't in `masks`, each entry in `masks` gets the radius instead.
    The result parses.
    """
    try:
        document = tomlkit.parse(text)
        if document.as_string() != text:
            # tomlkit moves every table of an array together
            raise EditError("its [[card]] and [[back]] tables are mixed, so group them first")

        shared = not _default_would_round_others(text, radius, masks)
        if shared:
            if "defaults" not in document:
                document = tomlkit.parse(_with_defaults(text, document))
            _set(document["defaults"], "corner_radius", radius)

        for kind, name_field in _NAME_FIELDS.items():
            for entry in document.get(kind, []):
                mask = masks.get((kind, str(entry[name_field])))
                if mask is not None:
                    _set(entry, "mask", list(mask))
                    if not shared:
                        _set(entry, "corner_radius", radius)
                    elif "corner_radius" in entry:
                        entry.remove("corner_radius")

        edited = document.as_string()
    except TOMLKitError as exc:
        raise EditError(f"can't edit the card list: {type(exc).__name__}") from None

    if "\r\n" in text:
        edited = re.sub(r"(?<!\r)\n", "\r\n", edited)

    _check(edited)
    return edited


def _default_would_round_others(
    text: str, radius: float, masks: Mapping[EntryName, Box]
) -> bool:
    """Whether an entry without a new mask would take a new radius from `[defaults]`"""
    cards = _check(text)
    current = None if cards.defaults is None else cards.defaults.corner_radius
    return current != radius and any(
        entry.corner_radius is None and entry.identity not in masks
        for entry in [*cards.card, *cards.back]
    )


def _check(edited: str) -> CardList:
    try:
        return parse(tomllib.loads(edited), CardList.binding)
    except tomllib.TOMLDecodeError:
        raise EditError("the card list isn't valid TOML") from None


def _with_defaults(text: str, document: tomlkit.TOMLDocument) -> str:
    """The text with an empty [defaults] above its first table, below any opening comment"""
    first = next((i for i, (key, _) in enumerate(document.body) if key is not None), None)
    if first is None or not isinstance(document.body[first][1], AoT):
        # Keys at the top level, such as `card = [...]`, have to stay above any table
        return f"{text}{'' if text.endswith('\n') else '\n'}\n[defaults]\n"

    before = [item for _, item in document.body[:first]]
    # A comment with no blank line under it belongs to the first table
    blank = [i for i, item in enumerate(before) if not item.as_string().strip()]
    kept = before[: blank[-1] + 1] if blank else before
    at = sum(len(item.as_string()) for item in kept)
    return f"{text[:at]}[defaults]\n\n{text[at:]}"


def _set(table: object, key: str, value: object) -> None:
    """Set a key, adding it after the table's last one"""
    if not isinstance(table, Table | InlineTable):
        raise EditError("can't edit the card list: unexpected layout")

    if key in table:
        if table[key] != value:
            table[key] = value
        return

    if isinstance(table, InlineTable):
        table[key] = value
        return

    # tomlkit would add it after the comments below, which belong to the next table
    body = table.value.body
    end = len(body)
    while end and body[end - 1][0] is None:
        end -= 1
    below = [item for _, item in body[end:] if isinstance(item, Comment | Whitespace)]
    del body[end:]
    table.append(key, value)
    for item in below:
        table.add(item)
