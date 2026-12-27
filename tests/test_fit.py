"""Fitting a deck's corner radius and masks, and writing them into its card list"""

from __future__ import annotations

import tomllib
from pathlib import Path

import numpy as np
import pytest
import tomli_w
from images import FILL, draw_card, inside_card, png, write

from lxx.cli import app
from lxx.decks.cut import TransformError, apply
from lxx.decks.find import CardNotFound
from lxx.decks.fit import DeckCorners, fit_deck_corners
from lxx.images.bindings import pixel_hash
from lxx.images.decode import RGBA
from lxx.images.transforms import rotate
from lxx.inputs.index import PixelIndex
from lxx.recipes.cards import CardList, parse
from lxx.recipes.edit import EditError, set_corners, write_corners

type Insets = tuple[float, float, float, float]

RADIUS = 30.0
SIZE = (500, 800)
WINDOW = 50
A, B, C = "a" * 64, "b" * 64, "c" * 64


def _card(insets: Insets, size: tuple[int, int] = SIZE) -> RGBA:
    return draw_card(*size, insets, RADIUS)


def _dark(art_inset: int | None = None) -> RGBA:
    """A back that's dark to its edge, with lighter art inside"""
    rgba = np.full((SIZE[1], SIZE[0], 4), 255, dtype=np.uint8)
    rgba[..., :3] = FILL
    if art_inset is not None:
        rgba[art_inset:-art_inset, art_inset:-art_inset, :3] = 150
    return rgba


def _entry(name: str, rgba: RGBA, **keys: object) -> dict[str, object]:
    field = "design" if name == "classic" else "ref"
    return {field: name, "pixels": pixel_hash(rgba), **keys}


@pytest.fixture
def scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LXX_INPUT_DIR", str(tmp_path / "scans"))
    return tmp_path / "scans"


def _save(scans: Path, *images: RGBA) -> None:
    for i, rgba in enumerate(images):
        write(scans / f"private-name-{i}.png", png(rgba))


def _fit(scans: Path, data: dict[str, object]) -> DeckCorners:
    with PixelIndex.open() as index:
        return fit_deck_corners(parse(data, CardList.binding), scans, index, window=WINDOW)


# ---------------------------------------------------------------------------
# The fit
# ---------------------------------------------------------------------------


def test_masks_leave_no_fill(scans: Path) -> None:
    cuts: list[Insets] = [(-3.4, 1.6, -2.2, -0.7), (0.3, 2.5, 1.5, -4.0)]
    images = [_card(insets) for insets in cuts]
    _save(scans, *images)
    # What an entry already has doesn't sway the fit
    old = {"corner_radius": 90, "mask": [40, 40, 400, 600]}
    data: dict[str, object] = {
        "card": [
            _entry("major_arcana.00", images[0]),
            _entry("major_arcana.01", images[1], **old),
        ]
    }
    fit = _fit(scans, data)
    assert fit.radius == RADIUS
    assert [found.mask for found in fit.fitted] == [(-3, 2, 502, 800), (1, 3, 498, 804)]

    for found, rgba, insets in zip(fit.fitted, images, cuts, strict=True):
        assert found.warnings == () and not found.flagged
        update = {"corner_radius": fit.radius, "mask": found.mask}
        cut = apply(rgba, found.entry.model_copy(update=update))
        fill = inside_card(*SIZE, insets, RADIUS) <= -0.5
        assert fill.any()
        assert not (cut[..., 3][fill] == 255).any()


def test_a_mask_is_in_the_rotated_images_coordinates(scans: Path) -> None:
    upright = _card((-2.0, 1.0, -1.0, 2.0))
    height, width = 900, 640
    # The card lies on a wider scan, and the crop is what the frame kept of it
    scan = np.full((height, width, 4), 255, dtype=np.uint8)
    scan[60:860, 100:600] = upright
    on_side = rotate(scan, 270)
    _save(scans, on_side)

    crop = [100, 60, 600, 860]
    entry = _entry("major_arcana.00", on_side, rotate=90, crop=crop)
    fit = _fit(scans, {"card": [entry]})
    assert fit.radius == pytest.approx(RADIUS, abs=0.5)
    assert fit.fitted[0].mask == pytest.approx((98, 61, 601, 858), abs=1)


@pytest.mark.parametrize("art_inset", [None, 15, 30])
def test_a_dark_back_isnt_fitted_and_gets_the_median_mask(
    scans: Path, art_inset: int | None
) -> None:
    # Two sizes: the median holds as an offset from each frame
    images = [
        _card((1.0, 2.0, 1.0, 3.0)),
        _card((1.0, 2.0, 1.0, 3.0), (520, 830)),
        _dark(art_inset),
    ]
    _save(scans, *images)
    fit = _fit(
        scans,
        {
            "card": [
                _entry("major_arcana.00", images[0]),
                _entry("major_arcana.01", images[1]),
            ],
            "back": [_entry("classic", images[2])],
        },
    )
    assert [found.mask for found in fit.fitted] == [
        pytest.approx((1, 2, 499, 797), abs=1),
        pytest.approx((1, 2, 519, 827), abs=1),
    ]
    assert fit.median_insets == pytest.approx((1, 2, 1, 3), abs=0.1)
    [missed] = fit.unfitted
    assert missed.entry.label == "back classic"
    assert missed.median_mask == pytest.approx((1, 2, 499, 797), abs=1)


def test_a_missing_image_and_a_crop_past_the_image_name_the_entry(scans: Path) -> None:
    rgba = _card((0.0, 0.0, 0.0, 0.0))
    _save(scans, rgba)
    with pytest.raises(CardNotFound, match="card major_arcana.01"):
        _fit(scans, {"card": [{"ref": "major_arcana.01", "pixels": A}]})
    with pytest.raises(TransformError, match="card major_arcana.00: crop"):
        _fit(scans, {"card": [_entry("major_arcana.00", rgba, crop=[0, 0, SIZE[0] + 1, 200])]})


# ---------------------------------------------------------------------------
# The edit
# ---------------------------------------------------------------------------

LIST = f"""\
# Standard Tarot

# The Fool, cut close
[[card]]
ref = "major_arcana.00"
pixels = "{A}"  # scanned twice

# The Magician
[[card]]
ref = "major_arcana.01"
corner_radius = 12  # by eye
mask = [ 0,0, 400, 600 ]  # by hand
pixels = "{B}"

[[back]]
design = "classic"
pixels = "{C}"
"""

# The back has no mask, so a default radius would round it
EDITED = f"""\
# Standard Tarot

# The Fool, cut close
[[card]]
ref = "major_arcana.00"
pixels = "{A}"  # scanned twice
mask = [-3, 2, 502, 800]
corner_radius = 30.0

# The Magician
[[card]]
ref = "major_arcana.01"
corner_radius = 30.0  # by eye
mask = [1, 3, 498, 804]  # by hand
pixels = "{B}"

[[back]]
design = "classic"
pixels = "{C}"
"""

SHARED = f"""\
# Standard Tarot

[defaults]
corner_radius = 30.0

# The Fool, cut close
[[card]]
ref = "major_arcana.00"
pixels = "{A}"  # scanned twice
mask = [-3, 2, 502, 800]

# The Magician
[[card]]
ref = "major_arcana.01"
mask = [1, 3, 498, 804]  # by hand
pixels = "{B}"

[[back]]
design = "classic"
pixels = "{C}"
mask = [0, 1, 500, 799]
"""

MASKS = {
    ("card", "major_arcana.00"): (-3, 2, 502, 800),
    ("card", "major_arcana.01"): (1, 3, 498, 804),
}


def test_an_edit_changes_only_the_corner_keys() -> None:
    assert set_corners(LIST, RADIUS, MASKS) == EDITED
    assert set_corners(EDITED, RADIUS, MASKS) == EDITED
    assert set_corners(LIST.replace("\n", "\r\n"), RADIUS, MASKS) == EDITED.replace(
        "\n", "\r\n"
    )


def test_the_radius_is_a_default_only_if_it_rounds_no_other_entry() -> None:
    masks = {**MASKS, ("back", "classic"): (0, 1, 500, 799)}
    assert set_corners(LIST, RADIUS, masks) == SHARED
    assert set_corners(EDITED, RADIUS, masks) == SHARED
    # The default is already this radius, so it changes nothing for the others
    assert set_corners(SHARED, RADIUS, MASKS) == SHARED

    # An entry left out keeps the radius and mask it has
    other = parse(tomllib.loads(set_corners(SHARED, 25.0, MASKS)), CardList.binding)
    assert [entry.corner_radius for entry in other.entries()] == [25.0, 25.0, RADIUS]


def test_defaults_that_exist_keep_their_keys() -> None:
    before = f"""\
[defaults]  # for all
crop = [0, 0, 500, 800]

[[card]]
ref = "major_arcana.00"
pixels = "{A}\""""
    assert set_corners(before, RADIUS, MASKS) == (
        before.replace("800]\n", "800]\ncorner_radius = 30.0\n")
        + "\nmask = [-3, 2, 502, 800]\n"
    )


def test_inline_entries_are_edited_too() -> None:
    before = f'card = [\n  {{ref = "major_arcana.00", pixels = "{A}"}}, # hi\n]\n'
    edited = set_corners(before, RADIUS, MASKS)
    assert "# hi" in edited
    [entry] = parse(tomllib.loads(edited), CardList.binding).entries()
    assert (entry.corner_radius, entry.mask) == (30.0, (-3, 2, 502, 800))


def test_an_edit_that_cant_be_made_leaves_the_file_alone(tmp_path: Path) -> None:
    path = tmp_path / "cards.toml"
    path.write_text(LIST)
    original = path.read_bytes()

    # The first mask is too small for the radius
    with pytest.raises(Exception, match="shorter side"):
        write_corners(path, original, RADIUS, {("card", "major_arcana.00"): (0, 0, 40, 40)})
    assert path.read_bytes() == original

    with pytest.raises(EditError, match="changed"):
        write_corners(path, original + b"\n", RADIUS, MASKS)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_tables_that_would_be_reordered_are_refused() -> None:
    mixed = LIST + f'\n[[card]]\nref = "major_arcana.02"\npixels = "{"d" * 64}"\n'
    with pytest.raises(EditError, match="group them"):
        set_corners(mixed, RADIUS, MASKS)


def test_a_write_follows_a_link_and_keeps_the_mode(tmp_path: Path) -> None:
    path, link = tmp_path / "cards.toml", tmp_path / "link.toml"
    path.write_text(LIST)
    path.chmod(0o640)
    link.symlink_to(path)
    write_corners(link, path.read_bytes(), RADIUS, MASKS)
    assert link.is_symlink()
    assert path.read_text() == EDITED
    assert path.stat().st_mode & 0o777 == 0o640


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------


def _run(capsys: pytest.CaptureFixture[str], *tokens: str) -> tuple[int, str, str]:
    code = app(["deck", "fit-corners", *tokens], result_action="return_value")
    assert isinstance(code, int)
    captured = capsys.readouterr()
    for name in ("private-name", "cards.toml", "scans"):
        assert name not in captured.out + captured.err
    return code, captured.out, captured.err


def _deck(tmp_path: Path, scans: Path) -> Path:
    # A card that's narrower at the bottom isn't only skewed, so its residuals are flagged
    odd = _card((0.0, 0.0, 0.0, 0.0))
    odd[400:] = _card((8.0, 0.0, 8.0, 0.0))[400:]
    images = [_card((-3.4, 1.6, -2.2, -0.7)), _card((0.3, 2.5, 1.5, -4.0)), odd, _dark()]
    _save(scans, *images)
    cards = [_entry(f"major_arcana.0{i}", rgba) for i, rgba in enumerate(images[:3])]
    path = tmp_path / "cards.toml"
    text = tomli_w.dumps({"card": cards, "back": [_entry("classic", images[3])]})
    path.write_text(text, encoding="utf-8")
    return path


def test_the_command_prints_toml_and_a_report(
    tmp_path: Path, scans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _deck(tmp_path, scans)
    before = path.read_bytes()
    code, out, err = _run(capsys, str(path), "--window", str(WINDOW))
    assert code == 0
    assert path.read_bytes() == before

    data = tomllib.loads(out)
    assert "defaults" not in data
    assert {c["corner_radius"] for c in data["card"]} == {RADIUS}
    assert [c["ref"] for c in data["card"]] == [f"major_arcana.0{i}" for i in range(3)]
    assert data["card"][0]["mask"] == [-3, 2, 502, 800]
    assert "back" not in data

    assert "warning: card major_arcana.02: the top left corner's residual is" in err
    assert "not fitted: back classic: no corner has a boundary" in err
    assert "median mask" in err
    assert "  on back classic: mask = [" in err


def test_the_command_writes_only_what_fits(
    tmp_path: Path, scans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _deck(tmp_path, scans)
    code, out, err = _run(capsys, str(path), "--window", str(WINDOW), "--write")
    assert (code, out) == (0, "")
    assert "unchanged: card major_arcana.02\nunchanged: back classic\n" in err

    data = tomllib.loads(path.read_text())
    assert "defaults" not in data
    assert data["card"][0]["mask"] == [-3, 2, 502, 800]
    entries = [*data["card"], *data["back"]]
    for key in ("mask", "corner_radius"):
        assert [key in entry for entry in entries] == [True, True, False, False]


def test_a_deck_that_fits_whole_shares_its_radius(
    tmp_path: Path, scans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rgba = _card((-3.4, 1.6, -2.2, -0.7))
    _save(scans, rgba)
    path = tmp_path / "cards.toml"
    path.write_text(tomli_w.dumps({"card": [_entry("major_arcana.00", rgba)]}))
    _, out, _ = _run(capsys, str(path), "--window", str(WINDOW))
    data = tomllib.loads(out)
    assert data["defaults"] == {"corner_radius": pytest.approx(RADIUS, abs=0.5)}
    assert [entry.keys() for entry in data["card"]] == [{"ref", "mask"}]


def test_the_command_fails_when_nothing_fits(
    tmp_path: Path, scans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dark = _dark()
    _save(scans, dark)
    path = tmp_path / "cards.toml"
    path.write_text(tomli_w.dumps({"back": [_entry("classic", dark)]}), encoding="utf-8")
    before = path.read_bytes()
    code, out, err = _run(capsys, str(path), "--write")
    assert (code, out) == (1, "")
    assert "error: no entry was fitted" in err
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "error: can't read or write a file"),
        (b"\xff", "error: the card list isn't UTF-8"),
        (b"[card", "error: the card list isn't valid TOML"),
        (f'card = [{{ref = "major_arcana.00", pixels = "{A}"}}]'.encode(), "no image in"),
    ],
)
def test_the_command_reports_a_bad_card_list(
    tmp_path: Path,
    scans: Path,
    capsys: pytest.CaptureFixture[str],
    content: bytes | None,
    message: str,
) -> None:
    scans.mkdir()
    path = tmp_path / "cards.toml"
    if content is not None:
        path.write_bytes(content)
    code, out, err = _run(capsys, str(path))
    assert (code, out) == (1, "")
    assert message in err
