"""shim around libarcana"""

from __future__ import annotations

import arcana_tarot as arcana


def is_custom_name(name: str) -> bool:
    # Stopgap:
    # libarcana doesn't have is_custom_name and is_valid_identifier allows digit prefix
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
    """A card's asset path, without its image root or extension"""
    # Stopgap: libarcana maps files to cards, but not cards to files
    canonical, colon, variant = ref.partition(":")
    stem = canonical.replace(".", "/")
    return f"{stem}.{variant}" if colon else stem


def back_asset_path(design: str) -> str:
    """A card back's asset path, without its image root or extension: `card_backs/classic`"""
    return f"card_backs/{design}"
