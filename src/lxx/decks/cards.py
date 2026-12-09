"""The card list of an image set, cards.toml (docs/RECIPE.md §9.3)

A card list names each card by its path in DECK.md's layout and by its binding's hash, and says
how the card is cut from its image: `rotate`, then `crop`, then a corner mask. `[defaults]`
holds the `crop`, `corner_radius` and `mask` that every card shares unless it sets its own.

The key a card is found by depends on the image set's binding. Everything that depends on it,
the `pixels` field and the rules about repeated hashes, sits in `ExactCard`, `ExactDrop` and
`_check_keys`, and `BINDINGS` picks the model, so a second binding adds its own beside them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from typing import Annotated, ClassVar, Final, Literal, Self

from pydantic import AfterValidator, BeforeValidator, Field, ValidationError, model_validator

from lxx.recipes.model import Finding, RecipeError, Strict, Text, fail, findings

FILE: Final = "cards.toml"

# ---------------------------------------------------------------------------
# Card paths: DECK.md's asset paths without their extension
# ---------------------------------------------------------------------------

_CUSTOM_NAME: Final = re.compile(r"[a-z_][a-z0-9_]*")
_CANONICAL_MAJOR: Final = re.compile(r"[0-9]{2}")
_SUITS: Final = frozenset({"wands", "cups", "swords", "pentacles"})
_RANKS: Final = frozenset(
    {
        *("ace", "two", "three", "four", "five", "six", "seven"),
        *("eight", "nine", "ten", "page", "knight", "queen", "king"),
    }
)
_RESERVED: Final = frozenset({"major_arcana", "minor_arcana"}) | _SUITS | _RANKS


def _custom(name: str, *, also_reserved: frozenset[str] = frozenset()) -> bool:
    return (
        _CUSTOM_NAME.fullmatch(name) is not None
        and name not in _RESERVED
        and name not in also_reserved
    )


# A custom suit or rank shares a name file's table with its `name_template` key
_NOT_SUIT_OR_RANK: Final = frozenset({"name_template"})


def _major(base: str) -> bool:
    return _CANONICAL_MAJOR.fullmatch(base) is not None or _custom(base)


def _suit(suit: str) -> bool:
    return suit in _SUITS or _custom(suit, also_reserved=_NOT_SUIT_OR_RANK)


def _rank(base: str) -> bool:
    return base in _RANKS or _custom(base, also_reserved=_NOT_SUIT_OR_RANK)


def _stem(stem: str, base_ok: Callable[[str], bool]) -> bool:
    """A file stem: a base, then an optional `.variant`"""
    base, dot, variant = stem.partition(".")
    return base_ok(base) and (not dot or _custom(variant))


def is_card_path(path: str) -> bool:
    """Whether `path` is a card's asset path in DECK.md's layout, without its extension"""
    match path.split("/"):
        case ["major_arcana", stem]:
            return _stem(stem, _major)
        case ["minor_arcana", suit, stem]:
            return _suit(suit) and _stem(stem, _rank)
        case ["card_backs", design]:
            # A card back's whole stem is its design key: backs have no variants
            return _custom(design)
        case _:
            return False


def _card_path(value: str) -> str:
    if not is_card_path(value):
        raise fail("not a card path in DECK.md's layout, such as major_arcana/00")
    return value


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------

type Box = tuple[int, int, int, int]
"""`[x0, y0, x1, y1]` in pixel edges of the rotated source image"""


def _tuple(value: object) -> object:
    # TOML arrays arrive as lists, and strict mode takes only a tuple for a tuple
    return tuple(value) if isinstance(value, list) else value


def _box(value: Box) -> Box:
    x0, y0, x1, y1 = value
    if not (x0 < x1 and y0 < y1):
        raise fail("must have x0 < x1 and y0 < y1")
    return value


def _crop(value: Box) -> Box:
    if value[0] < 0 or value[1] < 0:
        raise fail("must lie inside the image, so x0 and y0 can't be negative")
    return value


def _rotate(value: int) -> int:
    if value not in (90, 180, 270):
        raise fail("must be 90, 180 or 270")
    return value


# Not a Literal: pydantic would take 90.0 for 90
Rotate = Annotated[int, AfterValidator(_rotate)]
Pixels = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
CardPath = Annotated[str, AfterValidator(_card_path)]
Crop = Annotated[Box, BeforeValidator(_tuple), AfterValidator(_box), AfterValidator(_crop)]
Mask = Annotated[Box, BeforeValidator(_tuple), AfterValidator(_box)]
Radius = Annotated[float, Field(gt=0, allow_inf_nan=False)]


def overlap(a: Box, b: Box) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


# ---------------------------------------------------------------------------
# The card list
# ---------------------------------------------------------------------------


class Defaults(Strict):
    crop: Crop | None = None
    corner_radius: Radius | None = None
    mask: Mask | None = None


class Transforms(Strict):
    """How a card is cut from its image, in the order they're applied"""

    rotate: Rotate | None = None
    crop: Crop | None = None
    corner_radius: Radius | None = None
    mask: Mask | None = None

    def bounds(self, size: tuple[int, int] | None = None) -> Box | None:
        """The corner mask's bounds: `mask`, else the crop, else the whole (rotated) image"""
        if self.mask is not None:
            return self.mask
        if self.crop is not None:
            return self.crop
        if size is not None:
            return (0, 0, *size)
        return None

    def problems(self, size: tuple[int, int] | None = None) -> list[tuple[str, str]]:
        """What breaks the rules once defaults are applied, as `(key, message)` pairs

        `size` is the rotated image's `(width, height)`. Without it, the rules that need the
        image are skipped.
        """
        out = []
        if self.mask is not None and self.corner_radius is None:
            out.append(("mask", "a mask needs a corner_radius"))
        if size is not None and self.crop is not None:
            width, height = size
            if self.crop[2] > width or self.crop[3] > height:
                out.append(("crop", "the crop runs past the rotated image"))
        frame = self.crop if self.crop is not None else (0, 0, *size) if size else None
        if self.mask is not None and frame is not None and not overlap(self.mask, frame):
            out.append(("mask", "the mask doesn't overlap the crop"))
        bounds = self.bounds(size)
        if self.corner_radius is not None and bounds is not None:
            shorter = min(bounds[2] - bounds[0], bounds[3] - bounds[1])
            if self.corner_radius > shorter / 2:
                message = "corner_radius is more than half the mask's shorter side"
                out.append(("corner_radius", message))
        return out


class ExactCard(Transforms):
    """A card of an exact binding, found by its pixels"""

    path: CardPath
    pixels: Pixels

    @property
    def key(self) -> str:
        return self.pixels


class ExactDrop(Strict):
    pixels: Pixels
    reason: Text

    @property
    def key(self) -> str:
        return self.pixels


class CardList(Strict):
    """cards.toml under an exact binding such as lxx-pixels/1"""

    binding: ClassVar[str] = "lxx-pixels/1"

    defaults: Defaults | None = None
    card: Annotated[list[ExactCard], Field(min_length=1)]
    drop: list[ExactDrop] = Field(default_factory=list)

    def cards(self) -> list[ExactCard]:
        """Each card with `[defaults]` applied where it doesn't set its own"""
        if self.defaults is None:
            return list(self.card)
        out = []
        for card in self.card:
            inherited = {
                key: value
                for key, value in self.defaults.model_dump(exclude_none=True).items()
                if getattr(card, key) is None
            }
            out.append(card.model_copy(update=inherited))
        return out

    @model_validator(mode="after")
    def _rules(self) -> Self:
        cards = self.cards()
        seen: dict[str, int] = {}
        for i, card in enumerate(cards):
            if card.path in seen:
                raise fail(f"card path repeats card[{seen[card.path]}]", ("card", i, "path"))
            seen[card.path] = i
            if problems := card.problems():
                key, message = problems[0]
                raise fail(message, ("card", i, key))
        _check_keys(cards, self.drop)
        return self


def _check_keys(cards: list[ExactCard], drops: Sequence[ExactDrop]) -> None:
    """Two cards may share a hash only if their crops differ. No hash is a card and a drop."""
    crops: dict[tuple[str, Box | None], int] = {}
    for i, card in enumerate(cards):
        key = (card.key, card.crop)
        if key in crops:
            raise fail(
                f"same pixels and crop as card[{crops[key]}]",
                ("card", i, "pixels"),
            )
        crops[key] = i
    keys = {card.key for card in cards}
    for i, drop in enumerate(drops):
        if drop.key in keys:
            raise fail("these pixels are also a card", ("drop", i, "pixels"))


BINDINGS: Final[dict[str, type[CardList]]] = {CardList.binding: CardList}


def parse(data: dict[str, object], binding: str, file: str = FILE) -> CardList:
    """Parse a card list read from TOML, under the image set's binding"""
    model = BINDINGS.get(binding)
    if model is None:
        raise RecipeError([Finding("error", file, "-", "unknown binding")])
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise RecipeError(findings(exc, file)) from None


# ---------------------------------------------------------------------------
# Drops, which need the input
# ---------------------------------------------------------------------------


def check_drops(
    cards: CardList,
    kind: Literal["fetched", "build-local"],
    images: Collection[str] = (),
    file: str = FILE,
) -> list[Finding]:
    """The drop rules, which need the input the card list reads

    A build-local input is exactly its cards, so its card list has no drops. A fetched input's
    images, given as their hashes under the binding, are each a card or a drop.
    """
    if kind == "build-local":
        return [
            Finding("error", file, f"drop[{i}]", "a build-local input's card list has no drops")
            for i in range(len(cards.drop))
        ]
    known = {card.key for card in cards.card} | {drop.key for drop in cards.drop}
    return [
        Finding("error", file, "-", f"the image with pixels {key} is neither a card nor a drop")
        for key in sorted(set(images) - known)
    ]
