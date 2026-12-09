"""The vocabulary: every term format 1 defines, by the key that takes it"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import AfterValidator

from lxx.recipes.toml import fail

type Slot = Literal["extract", "binding", "parser", "method"]

# A recipe may name a term lxx doesn't build yet: the build refuses it, not the schema
TERMS: Final[dict[Slot, tuple[str, ...]]] = {
    "extract": ("plain/1", "mobi6-html/1"),
    "binding": ("lxx-pixels/1",),
    "parser": ("spans/1",),
    "method": ("assemble-pack/1", "assemble-deck/1"),
}


def unknown(slot: Slot) -> str:
    """The message for a term the slot doesn't define, listing those it does"""
    return f"unknown term; this tool supports {', '.join(TERMS[slot])}"


def term(slot: Slot) -> AfterValidator:
    """Refuses a string that isn't one of the slot's terms"""

    def check(value: str) -> str:
        if value not in TERMS[slot]:
            raise fail(unknown(slot))
        return value

    return AfterValidator(check)
