"""The cards.toml card list, on invented card lists"""

from __future__ import annotations

import tomllib

import pytest

from lxx.arcana import is_card_ref
from lxx.images.hashes import PixelHash
from lxx.recipes.cards import CardList, ExactBack, ExactCard, check_drops, parse
from lxx.recipes.model import Finding, RecipeError

A = PixelHash("a" * 64)
B = PixelHash("b" * 64)
C = PixelHash("c" * 64)
D = PixelHash("d" * 64)
EXACT = "lxx-pixels/1"


def cards(text: str) -> CardList:
    return parse(tomllib.loads(text), EXACT)


def problems(text: str) -> list[Finding]:
    with pytest.raises(RecipeError) as exc:
        cards(text)
    return exc.value.findings


def only(text: str) -> Finding:
    (finding,) = problems(text)
    return finding


def card(extra: str = "", ref: str = "major_arcana.00", pixels: str = A) -> str:
    return f'[[card]]\nref = "{ref}"\npixels = "{pixels}"\n{extra}\n'


def back(extra: str = "", design: str = "classic", pixels: str = B) -> str:
    return f'[[back]]\ndesign = "{design}"\npixels = "{pixels}"\n{extra}\n'


# --- round trips -------------------------------------------------------------------

FULL = f"""
[defaults]
crop = [10, 20, 810, 1420]
corner_radius = 24.5
mask = [10, 20, 810, 1440]

[[card]]
ref = "major_arcana.00"
pixels = "{A}"
rotate = 90

[[card]]
ref = "minor_arcana.stars.ace:dark"
pixels = "{B}"
crop = [0, 0, 800, 1400]
corner_radius = 30
mask = [-5, 0, 800, 1450]

[[back]]
design = "classic"
pixels = "{D}"
crop = [0, 0, 820, 1440]

[[drop]]
pixels = "{C}"
reason = "a duplicate scan"
"""


def test_a_full_card_list_round_trips() -> None:
    parsed = cards(FULL)
    dumped = parsed.model_dump(exclude_unset=True)
    assert CardList.model_validate(dumped) == parsed
    assert parsed.card[1].mask == (-5, 0, 800, 1450)
    assert parsed.card[1].corner_radius == 30.0


def test_defaults_apply_where_an_entry_sets_nothing() -> None:
    first, second, third = cards(FULL).entries()
    assert (first.crop, first.corner_radius, first.mask) == (
        (10, 20, 810, 1420),
        24.5,
        (10, 20, 810, 1440),
    )
    assert first.rotate == 90
    assert (second.crop, second.corner_radius, second.mask) == (
        (0, 0, 800, 1400),
        30.0,
        (-5, 0, 800, 1450),
    )
    # Every kind takes the defaults, and overrides them the same way
    assert (third.crop, third.corner_radius, third.mask) == (
        (0, 0, 820, 1440),
        24.5,
        (10, 20, 810, 1440),
    )


def test_the_smallest_card_list() -> None:
    parsed = cards(card())
    assert parsed.defaults is None
    assert parsed.drop == []
    assert parsed.entries()[0].crop is None
    assert parsed.back == []


# --- refusals ----------------------------------------------------------------------


def test_at_least_one_entry() -> None:
    for text in ("", "card = []", "card = []\nback = []"):
        assert only(text).message == "a card list needs at least one [[card]] or [[back]]"


def test_an_image_set_may_hold_only_backs() -> None:
    (entry,) = cards(back()).entries()
    assert entry.label == "back classic"


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("bogus = 1\n" + card(), "bogus"),
        (card("bogus = 1"), "card[0].bogus"),
        ("schema = 1\n" + card(), "schema"),
        ("[defaults]\nrotate = 90\n" + card(), "defaults.rotate"),
        (back("variant = 1"), "back[0].variant"),
        (card('design = "classic"'), "card[0].design"),
        (back('ref = "major_arcana.00"'), "back[0].ref"),
        (
            card() + f'[[drop]]\npixels = "{B}"\nreason = "x"\nref = "major_arcana.01"\n',
            "drop[0].ref",
        ),
    ],
)
def test_unknown_keys(text: str, key: str) -> None:
    finding = only(text)
    assert (finding.key, finding.message) == (key, "unknown key")


@pytest.mark.parametrize(
    "pixels",
    ["A" * 64, "a" * 63, "a" * 65, "g" * 64, ""],
)
def test_pixels_are_64_lowercase_hex(pixels: str) -> None:
    assert only(card(pixels=pixels)).key == "card[0].pixels"


@pytest.mark.parametrize("value", ["0", "45", "360", "-90", "90.0", "true", '"90"'])
def test_rotate(value: str) -> None:
    assert only(card(f"rotate = {value}")).key.startswith("card[0].rotate")


@pytest.mark.parametrize("value", [90, 180, 270])
def test_rotate_accepts(value: int) -> None:
    assert cards(card(f"rotate = {value}")).card[0].rotate == value


@pytest.mark.parametrize(
    "value",
    [
        "[0, 0, 0, 10]",
        "[0, 10, 10, 10]",
        "[5, 0, 4, 10]",
        "[-1, 0, 10, 10]",
        "[0, -1, 10, 10]",
        "[0, 0, 10]",
        "[0, 0, 10, 10, 10]",
        "[0, 0, 10.0, 10]",
        "[0, 0, true, 10]",
        '"0 0 10 10"',
    ],
)
def test_crop(value: str) -> None:
    assert only(card(f"crop = {value}")).key.startswith("card[0].crop")


@pytest.mark.parametrize(
    "value",
    [
        "[0, 0, 0, 10]",
        "[0, 10, 10, 5]",
        "[0, 0, 10]",
        "[0, 0, 10.5, 10]",
    ],
)
def test_mask(value: str) -> None:
    finding = only(card(f"corner_radius = 1\nmask = {value}"))
    assert finding.key.startswith("card[0].mask")


def test_a_mask_may_lie_outside_the_image() -> None:
    parsed = cards(card("corner_radius = 1\nmask = [-50, -50, 10, 10]"))
    assert parsed.card[0].mask == (-50, -50, 10, 10)


@pytest.mark.parametrize("value", ["0", "-1", "0.0", "inf", "nan", "true", '"1"'])
def test_corner_radius_is_a_positive_number(value: str) -> None:
    assert only(card(f"corner_radius = {value}")).key.startswith("card[0].corner_radius")


def test_corner_radius_is_at_most_half_the_masks_shorter_side() -> None:
    assert cards(card("corner_radius = 5\nmask = [0, 0, 10, 40]"))
    finding = only(card("corner_radius = 5.5\nmask = [0, 0, 10, 40]"))
    assert finding.key == "card[0].corner_radius"


def test_without_a_mask_the_radius_is_checked_against_the_crop() -> None:
    assert cards(card("corner_radius = 10\ncrop = [0, 0, 20, 40]"))
    assert only(card("corner_radius = 10.5\ncrop = [0, 0, 20, 40]")).key == (
        "card[0].corner_radius"
    )
    # Against the mask when there is one, however small the crop
    assert cards(card("corner_radius = 10\ncrop = [0, 0, 5, 5]\nmask = [0, 0, 20, 20]"))


def test_a_mask_needs_a_radius() -> None:
    finding = only(card("mask = [0, 0, 10, 10]"))
    assert (finding.key, finding.message) == ("card[0].mask", "a mask needs a corner_radius")


def test_a_default_mask_needs_a_radius_somewhere() -> None:
    text = "[defaults]\nmask = [0, 0, 10, 10]\n" + card("corner_radius = 2")
    assert cards(text)
    assert only("[defaults]\nmask = [0, 0, 10, 10]\n" + card()).key == "card[0].mask"


def test_a_mask_must_overlap_the_crop() -> None:
    finding = only(card("crop = [0, 0, 10, 10]\ncorner_radius = 1\nmask = [10, 0, 20, 10]"))
    assert finding.key == "card[0].mask"
    assert cards(card("crop = [0, 0, 10, 10]\ncorner_radius = 1\nmask = [9, 9, 20, 20]"))


def test_a_card_overrides_a_default() -> None:
    text = "[defaults]\ncorner_radius = 50\n" + card("crop = [0, 0, 20, 20]\ncorner_radius = 2")
    assert cards(text).entries()[0].corner_radius == 2.0
    # The default alone would be too big for this crop
    finding = only("[defaults]\ncorner_radius = 50\n" + card("crop = [0, 0, 20, 20]"))
    assert finding.key == "card[0].corner_radius"


# --- names --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ref",
    [
        "major_arcana.00",
        "major_arcana.21",
        "major_arcana.99",
        "major_arcana.the_morning",
        "major_arcana._hidden",
        "major_arcana.06:two_women",
        "major_arcana.the_morning:dark",
        "minor_arcana.wands.ace",
        "minor_arcana.stars.ace",
        "minor_arcana.stars.comet:v2",
    ],
)
def test_card_refs(ref: str) -> None:
    assert is_card_ref(ref)


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "major_arcana",
        "major_arcana.0",
        "major_arcana.000",
        "major_arcana.The_Morning",
        "major_arcana.the-morning",
        "major_arcana.06:",
        "major_arcana.06:2women",
        "major_arcana.06:a:b",
        "major_arcana.06.two_women",
        "major_arcana/06",
        "minor_arcana.wands",
        "minor_arcana.1stars.ace",
        "minor_arcana.wands.ace.extra",
        "card_backs.default",
        "h1200.major_arcana.00",
        " major_arcana.00",
    ],
)
def test_not_card_refs(ref: str) -> None:
    assert not is_card_ref(ref)


def test_an_invalid_ref_is_refused_without_quoting_it() -> None:
    finding = only(card(ref="major_arcana.The_Morning"))
    assert finding.key == "card[0].ref"
    assert "Morning" not in finding.message


@pytest.mark.parametrize("design", ["default", "classic_2", "_plain"])
def test_design_keys(design: str) -> None:
    assert cards(back(design=design)).back[0].design == design


@pytest.mark.parametrize(
    "design",
    ["", "Classic", "9lives", "classic.dark", "classic:dark", "card_backs/classic", "a-b"],
)
def test_not_design_keys(design: str) -> None:
    assert only(back(design=design)).key == "back[0].design"


def test_names_are_unique_within_a_kind() -> None:
    finding = only(card() + card(pixels=B))
    assert (finding.key, finding.message) == ("card[1].ref", "repeats card[0]")
    finding = only(card() + back() + back(pixels=C))
    assert (finding.key, finding.message) == ("back[1].design", "repeats back[0]")


def test_a_card_and_a_back_never_share_an_identity() -> None:
    # A design key and a card reference are different names even when spelled alike
    entries = cards(card(ref="major_arcana.classic") + back()).entries()
    assert [e.label for e in entries] == ["card major_arcana.classic", "back classic"]


@pytest.mark.parametrize(
    ("entry", "path"),
    [
        (ExactCard(ref="major_arcana.00", pixels=A), "major_arcana/00"),
        (ExactCard(ref="major_arcana.06:two_women", pixels=A), "major_arcana/06.two_women"),
        (ExactCard(ref="minor_arcana.cups.ace", pixels=A), "minor_arcana/cups/ace"),
        (ExactCard(ref="minor_arcana.stars.comet:v2", pixels=A), "minor_arcana/stars/comet.v2"),
        (ExactBack(design="classic", pixels=A), "card_backs/classic"),
    ],
)
def test_asset_paths(entry: ExactCard | ExactBack, path: str) -> None:
    assert entry.asset_path == path


# --- repeated pixels ---------------------------------------------------------------


def test_one_image_may_hold_several_cards_with_different_crops() -> None:
    text = card("crop = [0, 0, 10, 10]") + card("crop = [10, 0, 20, 10]", ref="major_arcana.01")
    assert len(cards(text).card) == 2


def test_the_same_pixels_and_crop_twice() -> None:
    text = card("crop = [0, 0, 10, 10]") + card("crop = [0, 0, 10, 10]", ref="major_arcana.01")
    assert only(text).key == "card[1].pixels"
    assert only(card() + card(ref="major_arcana.01")).key == "card[1].pixels"


def test_repeated_pixels_across_kinds() -> None:
    finding = only(card() + back(pixels=A))
    assert (finding.key, finding.message) == (
        "back[0].pixels",
        "same pixels and crop as card[0]",
    )
    # One scan holding a card and a back, cut apart
    assert cards(card("crop = [0, 0, 10, 10]") + back("crop = [10, 0, 20, 10]", pixels=A))


def test_defaults_count_when_comparing_crops() -> None:
    text = "[defaults]\ncrop = [0, 0, 10, 10]\n" + card()
    same = text + card("crop = [0, 0, 10, 10]", ref="major_arcana.01")
    assert only(same).key == "card[1].pixels"
    assert cards(text + card("crop = [1, 0, 10, 10]", ref="major_arcana.01"))


def test_a_hash_is_not_an_entry_and_a_drop() -> None:
    finding = only(card() + f'[[drop]]\npixels = "{A}"\nreason = "unused"\n')
    assert (finding.key, finding.message) == ("drop[0].pixels", "these pixels are also a card")
    finding = only(card() + back() + f'[[drop]]\npixels = "{B}"\nreason = "unused"\n')
    assert finding.message == "these pixels are also a back"


def test_a_drop_has_a_reason() -> None:
    assert only(card() + f'[[drop]]\npixels = "{B}"\nreason = ""\n').key == "drop[0].reason"
    assert only(card() + f'[[drop]]\npixels = "{B}"\n').key == "drop[0].reason"


def test_an_unknown_binding() -> None:
    with pytest.raises(RecipeError) as exc:
        parse(tomllib.loads(card()), "lxx-pixels/2")
    assert exc.value.findings[0].message == "unknown binding"


# --- drops, which need the input ---------------------------------------------------

WITH_DROP = card() + back() + f'[[drop]]\npixels = "{C}"\nreason = "a duplicate scan"\n'


def test_a_build_local_card_list_has_no_drops() -> None:
    (finding,) = check_drops(cards(WITH_DROP), "build-local")
    assert (finding.key, finding.file) == ("drop[0]", "cards.toml")
    assert check_drops(cards(card()), "build-local") == []


def test_a_fetched_inputs_images_are_each_an_entry_or_a_drop() -> None:
    parsed = cards(WITH_DROP)
    assert check_drops(parsed, "fetched", {A, B, C}) == []
    (finding,) = check_drops(parsed, "fetched", {A, B, C, D}, file="scans/cards.toml")
    assert finding.file == "scans/cards.toml"
    assert D in finding.message
    assert "in no [[card]], [[back]] or [[drop]]" in finding.message
