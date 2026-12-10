"""lxx-deck-content/1, on hand-built lists"""

from __future__ import annotations

import hashlib

import pytest

from lxx.decks.content import UnhashablePath, deck_content_digest, image_path

FILES = [("deck.toml", "2" * 64), ("ATTRIBUTION.md", "1" * 64)]
IMAGES = [
    (image_path(2400, "major_arcana/00"), "4" * 64),
    (image_path(750, "card_backs/default"), "5" * 64),
    (image_path(1200, "major_arcana/00"), "3" * 64),
]


def test_the_definition_is_pinned() -> None:
    # Changing this hash means a new digest, never a new value for lxx-deck-content/1
    assert deck_content_digest(FILES, IMAGES) == (
        "967cf3a134e47a11c605926b4887895b1e6ac70b0672a665be817a15d4d52df1"
    )


def test_the_digest_is_its_definition() -> None:
    # Sorted by bytes: uppercase before lowercase, and h750 after h2400
    by_hand = hashlib.sha256(
        b"lxx-deck-content/1\n"
        + b"ATTRIBUTION.md " + b"1" * 64 + b"\n"
        + b"deck.toml " + b"2" * 64 + b"\n"
        + b"h1200/major_arcana/00 " + b"3" * 64 + b"\n"
        + b"h2400/major_arcana/00 " + b"4" * 64 + b"\n"
        + b"h750/card_backs/default " + b"5" * 64 + b"\n"
    ).hexdigest()  # fmt: skip
    assert deck_content_digest(FILES, IMAGES) == by_hand


def test_the_order_given_doesnt_matter() -> None:
    assert deck_content_digest(FILES[::-1], IMAGES[::-1]) == deck_content_digest(FILES, IMAGES)


def test_every_line_counts() -> None:
    digest = deck_content_digest(FILES, IMAGES)
    assert deck_content_digest(FILES, IMAGES[:-1]) != digest
    assert deck_content_digest(FILES, [*IMAGES[:-1], (IMAGES[-1][0], "6" * 64)]) != digest
    assert deck_content_digest(FILES, [*IMAGES[:-1], ("h1200/major_arcana/01", "3" * 64)]) != (
        digest
    )


def test_an_image_path_has_no_extension() -> None:
    assert image_path(60, "major_arcana/00") == "h60/major_arcana/00"


@pytest.mark.parametrize(
    "path", ["notes here.md", "notes\nhere.md"], ids=["space", "line-feed"]
)
def test_a_path_that_would_blur_its_line_is_refused(path: str) -> None:
    with pytest.raises(UnhashablePath) as caught:
        deck_content_digest([*FILES, (path, "1" * 64)], IMAGES)
    assert "notes" not in str(caught.value)


def test_a_repeated_path_is_refused() -> None:
    with pytest.raises(UnhashablePath, match="twice"):
        deck_content_digest(FILES, [*IMAGES, IMAGES[0]])
