"""Building a deck end to end from drawn scans"""

from __future__ import annotations

import hashlib
import shutil
import time
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

import pytest
import tomli_w
from decks import SLUG, Setup, back_image, card_image, setup
from images import encode, image, write
from PIL import Image
from recipes import RecipeFixture, put, remove

from lxx.archive import DECK_MIMETYPE
from lxx.decks.build import Built, build_deck
from lxx.decks.errors import BuildError, UnknownInput
from lxx.decks.find import CardNotFound
from lxx.decks.progress import Step
from lxx.decks.write import as_finished
from lxx.images.bindings import pixel_hash
from lxx.images.decode import decode
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.load import load

# A change here means every deck's content changed: see test_scale's pinned pixels first
CONTENT = "20ec9460fc8f7652e182b76317f5cc79c66be395eddcc6edfb16cda1eddb183f"

WEBP: dict[str, object] = {"format": "webp"}
LOSSLESS: dict[str, object] = {"format": "webp", "lossless": True}


def _build(
    s: Setup,
    out: Path | None = None,
    jobs: int = 1,
    encoding: Encoding | None = None,
    **inputs: Path,
) -> Built:
    return build_deck(load(s.recipe), out or s.out, inputs, jobs=jobs, encoding=encoding)


def _files(directory: Path) -> dict[str, bytes]:
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def test_a_deck_is_written_packed_and_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    built = _build(s)

    assert built.container == s.out / f"{SLUG}.tarotdeck"
    assert sorted(p.name for p in s.out.iterdir()) == [
        SLUG,
        f"{SLUG}.provenance.toml",
        f"{SLUG}.tarotdeck",
    ]
    assert sorted(_files(built.deck)) == [
        "ATTRIBUTION.md",
        "deck.toml",
        "h120/card_backs/default.png",
        "h120/major_arcana/00.png",
        "h60/card_backs/default.png",
        "h60/major_arcana/00.png",
    ]
    assert (built.cards, built.backs, built.heights) == (1, 1, (120, 60))
    assert built.sha256 == hashlib.sha256(built.container.read_bytes()).hexdigest()


def test_the_container_holds_the_deck_after_its_mimetype(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    built = _build(s)
    deck = _files(built.deck)
    with zipfile.ZipFile(built.container) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        assert archive.read("mimetype") == DECK_MIMETYPE.encode()
        assert names[1:] == sorted(deck, key=str.encode)
        assert {name: archive.read(name) for name in names[1:]} == deck
    assert deck["deck.toml"] == (s.recipe / "deck.toml").read_bytes()


def test_the_images_are_cut_and_scaled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch)
    built = _build(s)
    with Image.open(built.deck / "h60/major_arcana/00.png") as card:
        assert (card.mode, card.size) == ("RGBA", (35, 60))
    with Image.open(built.deck / "h120/card_backs/default.png") as back:
        # The back's corners are masked, its middle stays opaque
        assert back.size == (64, 120)
        assert back.getpixel((0, 0))[3] == 0  # ty: ignore[not-subscriptable]
        assert back.getpixel((33, 60))[3] == 255  # ty: ignore[not-subscriptable]


def test_two_builds_write_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    first = _build(s, tmp_path / "one")
    second = _build(s, tmp_path / "two")
    assert first.container.read_bytes() == second.container.read_bytes()
    assert first.provenance.read_bytes() == second.provenance.read_bytes()


def test_moved_and_resaved_scans_build_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    before = _build(s, tmp_path / "before")

    shutil.rmtree(s.scans)
    write(s.scans / "a" / "b" / "card.tiff", encode(image(card_image()), "TIFF"))
    write(
        s.scans / "c" / "back.webp",
        encode(image(back_image()), "WEBP", lossless=True, exact=True),
    )
    after = _build(s, tmp_path / "after")

    assert after.sha256 == before.sha256
    assert after.provenance.read_bytes() == before.provenance.read_bytes()


def test_the_content_is_pinned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch)
    assert _build(s).content == CONTENT


def _content_by_hand(deck: Path) -> str:
    """lxx-deck-content/1 from its definition, over a lossless deck's files"""
    lines = []
    for name, data in _files(deck).items():
        path = PurePosixPath(name)
        if path.parts[0].startswith("h") and path.suffix in (".png", ".webp"):
            lines.append((str(path.with_suffix("")), pixel_hash(decode(data))))
        else:
            lines.append((name, hashlib.sha256(data).hexdigest()))
    text = "".join(f"{p} {h}\n" for p, h in sorted(lines, key=lambda line: line[0].encode()))
    return hashlib.sha256(f"lxx-deck-content/1\n{text}".encode()).hexdigest()


@pytest.mark.parametrize("encoding", [None, LOSSLESS], ids=["png", "lossless-webp"])
def test_the_content_is_the_decks_files_and_pixels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: dict[str, object] | None
) -> None:
    patches = () if encoding is None else (put("/build/deck/encoding", encoding),)
    built = _build(setup(tmp_path, monkeypatch, *patches))
    assert built.content == _content_by_hand(built.deck)


def test_every_encoding_builds_the_same_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds = [
        _build(setup(tmp_path / name, monkeypatch, put("/build/deck/encoding", encoding)))
        for name, encoding in (
            ("png", {"format": "png", "level": 1}),
            ("webp", WEBP),
            ("lossless", LOSSLESS),
        )
    ]
    assert {built.content for built in builds} == {CONTENT}
    assert len({built.sha256 for built in builds}) == 3


def test_a_lossless_deck_can_be_checked_by_its_pixels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _build(setup(tmp_path, monkeypatch, put("/build/deck/encoding", LOSSLESS)))
    record = tomllib.loads(built.provenance.read_text())
    by_entry = {(e["kind"], e["key"]): e["pixels_out"] for e in record["entry"]}
    paths = {
        ("card", "major_arcana.00"): "major_arcana/00",
        ("back", "default"): "card_backs/default",
    }
    for identity, path in paths.items():
        for height in ("h120", "h60"):
            data = (built.deck / height / f"{path}.webp").read_bytes()
            assert pixel_hash(decode(data)) == by_entry[identity][height]


def test_worker_processes_build_the_same_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    steps: list[Step] = []
    built = build_deck(load(s.recipe), s.out, progress=steps.append, jobs=2)
    assert built.content == CONTENT
    assert [step.phase for step in steps if step.done == step.total] == [
        "indexing",
        "writing",
        "packing",
    ]
    assert {step.label for step in steps} == {"", "card major_arcana.00", "back default"}


def _wait_for_go(item: tuple[str, Path]) -> str:
    """A worker: "slow" waits for the consumer's signal, so it can only finish second"""
    name, go = item
    if name == "slow":
        deadline = time.monotonic() + 10
        while not go.exists():
            if time.monotonic() > deadline:
                return "timed out"
            time.sleep(0.01)
    return name


def test_results_arrive_as_each_job_finishes(tmp_path: Path) -> None:
    # Each result is yielded while other jobs are still running, so progress moves during
    # the writing and not all at once at its end
    go = tmp_path / "go"
    seen = []
    for (name, _), result in as_finished(_wait_for_go, [("slow", go), ("fast", go)], 2):
        seen.append(result)
        if name == "fast":
            go.touch()
    assert seen == ["fast", "slow"]


def test_the_first_failure_is_raised(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError):
        list(as_finished(_reciprocal, [1, 0, 2], 2))


def _reciprocal(n: int) -> float:
    return 1 / n


def test_a_scan_changed_since_it_was_indexed_is_found_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    _build(s, tmp_path / "first")
    # Each file now holds the other's pixels, and the index hasn't seen it yet
    card, back = s.scans / "front-of-the-fool.png", s.scans / "the-back.png"
    card_bytes, back_bytes = card.read_bytes(), back.read_bytes()
    card.write_bytes(back_bytes)
    back.write_bytes(card_bytes)
    assert _build(s, jobs=2).content == CONTENT


@pytest.mark.parametrize("ok", [True, False], ids=["built", "failed"])
def test_no_staging_is_left_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ok: bool
) -> None:
    patches = () if ok else (put("/expect/cards", 5),)
    s = setup(tmp_path, monkeypatch, *patches)
    if ok:
        _build(s)
    else:
        with pytest.raises(BuildError):
            _build(s)
    assert list((tmp_path / "cache" / "lxx" / "build").iterdir()) == []
    assert [p.name for p in s.out.iterdir() if p.name.startswith(".")] == []


def test_a_webp_deck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch, put("/build/deck/encoding", WEBP))
    built = _build(s)
    assert sorted(name for name in _files(built.deck) if name.startswith("h")) == [
        "h120/card_backs/default.webp",
        "h120/major_arcana/00.webp",
        "h60/card_backs/default.webp",
        "h60/major_arcana/00.webp",
    ]
    with Image.open(built.deck / "h60/major_arcana/00.webp") as card:
        assert (card.format, card.mode, card.size) == ("WEBP", "RGBA", (35, 60))
    record = tomllib.loads(built.provenance.read_text())
    assert set(record["tools"]) == {"lxx", "pillow", "numpy", "pillow-webp"}
    assert record["build"]["encoding"] == {
        "format": "webp",
        "lossless": False,
        "quality": 90,
        "method": 4,
    }
    assert built.content == CONTENT


def test_a_recipe_without_an_encoding_builds_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _build(setup(tmp_path, monkeypatch, remove("/build/deck/encoding")))
    assert built.encoding == PngEncoding(format="png", level=6)
    assert (built.deck / "h60/major_arcana/00.png").is_file()
    record = tomllib.loads(built.provenance.read_text())
    assert record["build"]["encoding"] == {"format": "png", "level": 6}


def test_the_builders_encoding_replaces_the_recipes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lossless = WebpEncoding(format="webp", lossless=True)
    built = _build(setup(tmp_path, monkeypatch), encoding=lossless)
    assert built.encoding == lossless
    assert (built.deck / "h60/major_arcana/00.webp").is_file()
    record = tomllib.loads(built.provenance.read_text())
    assert record["build"]["encoding"] == lossless.model_dump()
    assert set(record["tools"]) == {"lxx", "pillow", "numpy", "pillow-webp"}
    assert built.content == CONTENT


def test_a_matching_expect_content_builds_quietly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch, put("/expect/content", CONTENT))
    assert _build(s).warnings == ()


def test_a_missing_expect_content_warns_with_the_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _build(setup(tmp_path, monkeypatch))
    assert built.warnings == (f"no [expect].content; the build is {built.content}",)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        (put("/expect/content", "0" * 64), r"\[expect\]\.content is 0{64}, and the build is"),
        (put("/expect/cards", 2), r"\[expect\]\.cards is 2, and the build has 1"),
        (put("/expect/backs", 0), r"\[expect\]\.backs is 0, and the build has 1"),
    ],
)
def test_a_mismatch_with_expect_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, patch: dict[str, object], message: str
) -> None:
    s = setup(tmp_path, monkeypatch, patch)
    with pytest.raises(BuildError, match=message):
        _build(s)
    assert list(s.out.iterdir()) == []


def test_a_failed_build_leaves_the_last_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    _build(s)
    before = _files(s.out)

    manifest = tomllib.loads((s.recipe / "arcana-build.toml").read_text())
    manifest["expect"]["cards"] = 5
    (s.recipe / "arcana-build.toml").write_text(tomli_w.dumps(manifest))
    with pytest.raises(BuildError):
        _build(s)
    assert _files(s.out) == before


def test_a_rebuild_replaces_the_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    _build(s)
    (s.out / SLUG / "stray.txt").write_text("left over")
    _build(s)
    assert not (s.out / SLUG / "stray.txt").exists()
    assert sorted(p.name for p in s.out.iterdir() if p.name.startswith(".")) == []


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


def test_provenance_records_the_build_and_names_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    built = _build(s)
    text = built.provenance.read_text()
    record = tomllib.loads(text)

    assert record["format"] == 1
    assert record["recipe"]["identifier"] == "example.standard/recipe/standard-tarot"
    assert len(record["recipe"]["sha256"]) == 64
    assert record["output"]["sha256"] == built.sha256
    assert record["output"]["content"] == built.content
    assert set(record["tools"]) == {"lxx", "pillow", "numpy", "pillow-zlib"}
    assert record["build"] == {
        "method": "assemble-deck/1",
        "heights": [120, 60],
        "filter": "lanczos",
        "width": "round-half-up",
        "encoding": {"format": "png", "level": 9},
    }
    assert [(e["kind"], e["key"], e["input"]) for e in record["entry"]] == [
        ("card", "major_arcana.00", "scans"),
        ("back", "default", "scans"),
    ]
    for entry in record["entry"]:
        assert list(entry["pixels_out"]) == ["h120", "h60"]
    for name in (str(tmp_path), "front-of-the-fool", "the-back", ".png"):
        assert name not in text


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_an_unknown_input_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(UnknownInput, match="--input other"):
        _build(s, other=s.scans)


def test_a_given_input_replaces_the_input_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    moved = tmp_path / "elsewhere"
    s.scans.rename(moved)
    monkeypatch.setenv("LXX_INPUT_DIR", str(tmp_path / "cache"))
    assert _build(s, scans=moved).content == CONTENT


def test_input_dir_replaces_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    monkeypatch.setenv("LXX_INPUT_DIR", str(tmp_path / "cache"))
    assert build_deck(load(s.recipe), s.out, input_dir=s.scans).content == CONTENT


def test_a_missing_card_is_named_by_kind_and_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    (s.scans / "front-of-the-fool.png").unlink()
    with pytest.raises(CardNotFound) as caught:
        _build(s)
    assert str(caught.value).startswith("card major_arcana.00: no image")
    assert str(tmp_path) not in str(caught.value)
    assert not s.out.exists() or list(s.out.iterdir()) == []


def test_an_upscale_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(tmp_path, monkeypatch, put("/build/deck/heights", [122, 60]))
    with pytest.raises(BuildError, match=r"^card major_arcana\.00: h122 is taller") as caught:
        _build(s)
    assert str(tmp_path) not in str(caught.value)
    assert list(s.out.iterdir()) == []


@pytest.mark.parametrize(
    ("files", "message"),
    [
        (["deck.toml"], "deck.toml would overwrite"),
        (["h60/notes.md"], "h60/notes.md would overwrite"),
        (["ATTRIBUTION.md", "ATTRIBUTION.md"], "listed twice"),
    ],
)
def test_a_file_that_collides_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: list[str], message: str
) -> None:
    s = setup(tmp_path, monkeypatch)
    write(s.recipe / "h60" / "notes.md", b"notes\n")
    manifest = tomllib.loads((s.recipe / "arcana-build.toml").read_text())
    manifest["build"]["deck"]["files"] = files
    (s.recipe / "arcana-build.toml").write_text(tomli_w.dumps(manifest))
    with pytest.raises(BuildError, match=message):
        _build(s)


@pytest.mark.parametrize(
    "name", ["notes here.md", "notes\nhere.md"], ids=["space", "line-feed"]
)
def test_a_file_the_digest_cant_hold_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    s = setup(tmp_path, monkeypatch)
    write(s.recipe / name, b"notes\n")
    manifest = tomllib.loads((s.recipe / "arcana-build.toml").read_text())
    manifest["build"]["deck"]["files"] = ["ATTRIBUTION.md", name]
    (s.recipe / "arcana-build.toml").write_text(tomli_w.dumps(manifest))
    with pytest.raises(BuildError, match=r"^\[build\.deck\]\.files\[1\]: ") as caught:
        _build(s)
    assert "notes" not in str(caught.value)


def test_an_output_inside_the_recipe_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    with pytest.raises(BuildError, match="inside the recipe"):
        _build(s, s.recipe / "dist")
    assert not (s.recipe / "dist").exists()
    # A path starting with . is outside the recipe and its package
    assert _build(s, s.recipe / ".dist").content == CONTENT


def test_a_fetched_image_input_isnt_built_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    recipe = RecipeFixture.EXAMPLE_TAROT.copy(tmp_path)
    with pytest.raises(BuildError, match="input scans: this lxx doesn't build fetched"):
        build_deck(load(recipe), tmp_path / "dist")


def test_a_pack_isnt_built_yet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    recipe = RecipeFixture.EXAMPLE_TAROT_MEANINGS.copy(tmp_path)
    with pytest.raises(BuildError, match="doesn't build assemble-pack/1 yet"):
        build_deck(load(recipe), tmp_path / "dist")


def test_a_hatch_isnt_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = setup(
        tmp_path,
        monkeypatch,
        remove("/build/method"),
        remove("/build/deck"),
        remove("/build/images"),
        put("/build/untrusted_build_command", ["true"]),
        put("/input/0/accepted", [{"sha256": "1" * 64, "size": 1, "format": "zip"}]),
    )
    with pytest.raises(BuildError, match="doesn't run a build hatch"):
        _build(s)


def test_every_missing_entry_is_named_before_anything_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(tmp_path, monkeypatch)
    for scan in s.scans.iterdir():
        scan.unlink()
    with pytest.raises(CardNotFound) as caught:
        _build(s)
    lines = str(caught.value).splitlines()
    assert [line.split(":")[0] for line in lines] == ["card major_arcana.00", "back default"]
