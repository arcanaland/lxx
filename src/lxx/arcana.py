"""DECK.md names, read through libarcana

This is the only module that imports arcana_tarot. Where its Python binding doesn't yet offer
something lxx needs, the stopgap is here, so it goes away in one place when libarcana adds it.
"""

from __future__ import annotations

import arcana_tarot as arcana


def is_custom_name(name: str) -> bool:
    """DECK.md's custom-name, without the reserved-name check libarcana doesn't bind yet"""
    # Stopgap: libarcana's is_custom_name isn't bound, and is_valid_identifier allows a leading
    # digit
    if not arcana.is_valid_identifier(name):
        return False

    return not name[0].isdigit()


def is_card_ref(ref: str) -> bool:
    """A card reference: a canonical ID, then an optional `:variant`"""
    # Stopgap: no card-reference parse is bound, so the variant is split off here
    canonical, colon, variant = ref.partition(":")
    if colon and not is_custom_name(variant):
        return False

    try:
        arcana.card_id.parse(canonical)
    except arcana.deck_error:
        return False

    return True


def card_asset_path(ref: str) -> str:
    """A card's asset path, without its image root or extension: `major_arcana/06.two_women`"""
    # Stopgap: libarcana maps files to cards, but not cards to files
    canonical, colon, variant = ref.partition(":")
    stem = canonical.replace(".", "/")
    return f"{stem}.{variant}" if colon else stem


def back_asset_path(design: str) -> str:
    """A card back's asset path, without its image root or extension: `card_backs/classic`"""
    return f"card_backs/{design}"
