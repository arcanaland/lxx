"""The provenance record written beside a built deck

It says what went into the build: the recipe package, the tools, the settings that fix the bytes
and each entry by its kind, key and binding hash. It names no path, file name, time or host, so
two builds of one recipe write the same record.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import version
from typing import Final

import tomli_w
from PIL import features

from lxx.images.scale import FILTER, WIDTH_RULE
from lxx.recipes.build import AssembleDeck, Encoding, PngEncoding, WebpEncoding
from lxx.recipes.cards import ExactEntry
from lxx.recipes.manifest import Recipe

FORMAT: Final = 1


@dataclass(frozen=True, slots=True)
class Record:
    """One entry as it was built"""

    input: str
    binding: str
    entry: ExactEntry


def tools(encoding: Encoding) -> dict[str, str]:
    """The versions that can change a deck's bytes"""
    out = {"lxx": version("lxx"), "pillow": version("pillow"), "numpy": version("numpy")}
    # Pillow's encoders use the libraries its wheel bundles, not Python's or the system's
    match encoding:
        case PngEncoding():
            out["pillow-zlib"] = features.version("zlib") or "unknown"
        case WebpEncoding():
            out["pillow-webp"] = features.version("webp") or "unknown"
    return out


def render(
    recipe: Recipe,
    method: AssembleDeck,
    recipe_sha256: str,
    package_sha256: str,
    records: list[Record],
) -> bytes:
    document = {
        "format": FORMAT,
        "recipe": {
            "identifier": recipe.recipe.identifier,
            "release": recipe.recipe.release,
            "sha256": recipe_sha256,
        },
        "output": {
            "kind": recipe.output.kind,
            "identifier": recipe.output.identifier,
            "version": recipe.output.version,
            "sha256": package_sha256,
        },
        "tools": tools(method.deck.encoding),
        "build": {
            "method": method.method,
            "heights": list(method.deck.heights),
            "filter": FILTER,
            "width": WIDTH_RULE,
            "encoding": method.deck.encoding.model_dump(),
        },
        "entry": [
            {
                "kind": record.entry.kind,
                "key": record.entry.name,
                "input": record.input,
                "binding": record.binding,
                "pixels": record.entry.pixels,
            }
            for record in records
        ],
    }
    return tomli_w.dumps(document).encode()
