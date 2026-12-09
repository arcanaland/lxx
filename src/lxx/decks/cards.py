"""The card list of an image set (cards.toml)"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Annotated, ClassVar, Final, Literal, Self, override

import arcana_tarot as arcana
from pydantic import AfterValidator, BeforeValidator, Field, ValidationError, model_validator

from lxx.recipes.model import Finding, RecipeError, Strict, Text, fail, findings

FILE: Final = "cards.toml"


def _custom_name(name: str) -> bool:
    if not arcana.is_valid_identifier(name):
        return False

    return not name[0].isdigit()


def is_card_ref(ref: str) -> bool:
    """A card reference: a canonical ID, then an optional `:variant`"""
    canonical, colon, variant = ref.partition(":")
    if colon and not _custom_name(variant):
        return False

    try:
        arcana.card_id.parse(canonical)
    except arcana.deck_error:
        return False

    return True


def _card_ref(value: str) -> str:
    # libarcana's own message quotes the value, and a finding never does
    if not is_card_ref(value):
        raise fail("not a card reference, such as major_arcana.00 or major_arcana.06:two_women")
    return value


def _design_key(value: str) -> str:
    if not _custom_name(value):
        raise fail("not a design key: a custom name such as classic")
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
CardRef = Annotated[str, AfterValidator(_card_ref)]
DesignKey = Annotated[str, AfterValidator(_design_key)]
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
    """How an artwork is cut from its image, in the order they're applied"""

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


class Entry(Transforms):
    """One artwork of a deck: its kind, DECK.md's key for it, and its transforms"""

    kind: ClassVar[str]
    name_field: ClassVar[str]
    """The TOML key that holds `name`"""

    @property
    def name(self) -> str:
        """DECK.md's key for the artwork"""
        raise NotImplementedError

    @property
    def asset_path(self) -> str:
        """DECK.md's asset path, without its image root or extension"""
        raise NotImplementedError

    @property
    def identity(self) -> tuple[str, str]:
        return (self.kind, self.name)

    @property
    def label(self) -> str:
        """How messages name it, such as `card major_arcana.06:two_women`"""
        return f"{self.kind} {self.name}"


class CardEntry(Entry):
    kind: ClassVar[str] = "card"
    name_field: ClassVar[str] = "ref"
    ref: CardRef

    @property
    @override
    def name(self) -> str:
        return self.ref

    @property
    @override
    def asset_path(self) -> str:
        canonical, colon, variant = self.ref.partition(":")
        stem = canonical.replace(".", "/")
        return f"{stem}.{variant}" if colon else stem


class BackEntry(Entry):
    kind: ClassVar[str] = "back"
    name_field: ClassVar[str] = "design"
    design: DesignKey

    @property
    @override
    def name(self) -> str:
        return self.design

    @property
    @override
    def asset_path(self) -> str:
        return f"card_backs/{self.design}"


# What depends on the binding: the key an artwork is found by


class Exact(Strict):
    """Found by its lxx-pixels/1 hash"""

    pixels: Pixels

    @property
    def binding_key(self) -> str:
        return self.pixels


class ExactCard(CardEntry, Exact):
    pass


class ExactBack(BackEntry, Exact):
    pass


class ExactDrop(Exact):
    reason: Text


type ExactEntry = ExactCard | ExactBack


class CardList(Strict):
    """cards.toml under an exact binding such as lxx-pixels/1"""

    binding: ClassVar[str] = "lxx-pixels/1"

    defaults: Defaults | None = None
    card: list[ExactCard] = Field(default_factory=list)
    back: list[ExactBack] = Field(default_factory=list)
    drop: list[ExactDrop] = Field(default_factory=list)

    def entries(self) -> list[ExactEntry]:
        """Every card, then every back, with `[defaults]` applied where it sets nothing"""
        return [self._defaulted(entry) for entry in [*self.card, *self.back]]

    def _defaulted[E: ExactEntry](self, entry: E) -> E:
        if self.defaults is None:
            return entry
        inherited = {
            key: value
            for key, value in self.defaults.model_dump(exclude_none=True).items()
            if getattr(entry, key) is None
        }
        return entry.model_copy(update=inherited)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        entries = self.entries()
        if not entries:
            raise fail("a card list needs at least one [[card]] or [[back]]")
        seen: dict[tuple[str, str], tuple[str, int]] = {}
        for entry, at in zip(entries, _locations(entries), strict=True):
            if entry.identity in seen:
                kind, i = seen[entry.identity]
                raise fail(f"repeats {kind}[{i}]", (*at, entry.name_field))
            seen[entry.identity] = at
            if problems := entry.problems():
                key, message = problems[0]
                raise fail(message, (*at, key))
        _check_keys(entries, self.drop)
        return self


def _locations(entries: Sequence[Entry]) -> list[tuple[str, int]]:
    """Each entry's `(table, index)` in the TOML"""
    counts: dict[str, int] = {}
    out = []
    for entry in entries:
        out.append((entry.kind, counts.get(entry.kind, 0)))
        counts[entry.kind] = counts.get(entry.kind, 0) + 1
    return out


def _check_keys(entries: Sequence[ExactEntry], drops: Sequence[ExactDrop]) -> None:
    """Two entries of any kind may share a hash only if their crops differ. No hash is an entry
    and a drop."""
    crops: dict[tuple[str, Box | None], tuple[str, int]] = {}
    for entry, at in zip(entries, _locations(entries), strict=True):
        key = (entry.binding_key, entry.crop)
        if key in crops:
            kind, i = crops[key]
            raise fail(f"same pixels and crop as {kind}[{i}]", (*at, "pixels"))
        crops[key] = at
    kinds = {entry.binding_key: entry.kind for entry in entries}
    for i, drop in enumerate(drops):
        if drop.binding_key in kinds:
            raise fail(
                f"these pixels are also a {kinds[drop.binding_key]}", ("drop", i, "pixels")
            )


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

    A build-local input is exactly its entries, so its card list has no drops. A fetched input's
    images, given as their hashes under the binding, are each an entry or a drop.
    """
    if kind == "build-local":
        return [
            Finding("error", file, f"drop[{i}]", "a build-local input's card list has no drops")
            for i in range(len(cards.drop))
        ]
    known = {entry.binding_key for entry in cards.entries()}
    known |= {drop.binding_key for drop in cards.drop}
    message = "the image with pixels {} is in no [[card]], [[back]] or [[drop]]"
    return [
        Finding("error", file, "-", message.format(key)) for key in sorted(set(images) - known)
    ]
