"""A synthetic deck recipe and its drawn scans, under tmp_path"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
import tomli_w
from images import drawn, png, write
from recipes import PatchOp, RecipeFixture, put

from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA

CARD_SEED, BACK_SEED = 11, 12
SLUG = "standard-tarot"
RECIPE_SLUG = "deck-standard-tarot"


def card_image() -> RGBA:
    return drawn(70, 121, seed=CARD_SEED)


def back_image() -> RGBA:
    rgba = drawn(66, 124, seed=BACK_SEED)
    rgba[..., 3] = 255
    return rgba


def card_list() -> dict[str, object]:
    return {
        "defaults": {"corner_radius": 8},
        "card": [
            # The frame cut off the card's top and left edges
            {
                "ref": "major_arcana.00",
                "pixels": pixel_hash(card_image()),
                "mask": [-2, -1, 70, 121],
            }
        ],
        "back": [{"design": "default", "pixels": pixel_hash(back_image())}],
    }


@dataclass(frozen=True, slots=True)
class Setup:
    recipe: Path
    scans: Path
    out: Path


def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *patches: PatchOp) -> Setup:
    """The Standard Tarot fixture with real hashes, heights 120 and 60, and its scans drawn"""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    scans = tmp_path / "scans"
    write(scans / "front-of-the-fool.png", png(card_image()))
    write(scans / "the-back.png", png(back_image()))
    monkeypatch.setenv("LXX_INPUT_DIR", str(scans))

    recipe = RecipeFixture.STANDARD_TAROT.copy(
        tmp_path,
        put("/build/deck/heights", [120, 60]),
        put("/build/deck/files", ["ATTRIBUTION.md"]),
        put("/expect", {"cards": 1, "backs": 1}),
        *patches,
    )
    (recipe / "cards.toml").write_text(tomli_w.dumps(card_list()), encoding="utf-8")
    (recipe / "ATTRIBUTION.md").write_text("Standard Tarot by Standard Playing Cards.\n")
    return Setup(recipe, scans, tmp_path / "dist")
