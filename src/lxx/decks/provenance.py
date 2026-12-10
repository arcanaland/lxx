"""The provenance record written beside a built deck

It says what went into the build: the recipe package, the tools, the settings that fix the
content and each entry by its kind, key and binding hash. It also records what came out: the
deck's content digest, each image's pixels at each height, and, as records of this build that
nothing checks, the encoding and the package file's hash. It names no path, file name, time or
host, so two builds of one recipe in one encoding write the same record.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import version
from typing import Final

import tomli_w
from PIL import features

from lxx.decks.content import ContentDigest
from lxx.hashes import FileSha256
from lxx.images.hashes import PixelHash
from lxx.images.scale import FILTER, WIDTH_RULE
from lxx.recipes.build import AssembleDeck
from lxx.recipes.cards import ExactEntry
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.manifest import Recipe

FORMAT: Final = 1


@dataclass(frozen=True, slots=True)
class Record:
    """One entry as it was built"""

    input: str
    binding: str
    entry: ExactEntry
    pixels_out: tuple[tuple[int, PixelHash], ...]
    """Each height and the pixel hash of what was encoded there"""


@dataclass(frozen=True, slots=True)
class Output:
    """What a build made"""

    content: ContentDigest
    sha256: FileSha256


def tools(encoding: Encoding) -> dict[str, str]:
    """The versions that can change a deck's content or its package file"""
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
    encoding: Encoding,
    recipe_sha256: FileSha256,
    output: Output,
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
            "content": output.content,
            "sha256": output.sha256,
        },
        "tools": tools(encoding),
        "build": {
            "method": method.method,
            "heights": list(method.deck.heights),
            "filter": FILTER,
            "width": WIDTH_RULE,
            "encoding": encoding.model_dump(),
        },
        "entry": [
            {
                "kind": record.entry.kind,
                "key": record.entry.name,
                "input": record.input,
                "binding": record.binding,
                "pixels": record.entry.pixels,
                "pixels_out": {f"h{height}": pixels for height, pixels in record.pixels_out},
            }
            for record in records
        ],
    }
    return tomli_w.dumps(document).encode()
