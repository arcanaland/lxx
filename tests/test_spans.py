"""The spans parser, on text written for these tests"""

import pytest
from esoterica_corpus.input import InputText
from esoterica_corpus.manifest import Mapping
from esoterica_corpus.records import Consumed, Entry, Record

from lxx.esoterica.spans import SpanError, SpanParser, digest

LINES = ["THE FIRST CARD", "", "One paragraph.", "", "Another.", "", "A caption."]
TEXT = InputText(LINES)


def mapping(*spans: dict[str, str]) -> Mapping:
    m = Mapping.model_validate({"output": {"filename": "x.toml"}})
    m._raw = {"spans": {"span": list(spans)}}
    return m


def span(lines: str, **fields: str) -> dict[str, str]:
    a, _, b = lines.partition("-")
    picked = tuple(t for t in LINES[int(a) - 1 : int(b or a)] if t.strip())
    return {"lines": lines, "sha256": digest(picked), **fields}


def parse(*spans: dict[str, str]) -> list[Record]:
    return list(SpanParser().parse(TEXT, mapping(*spans)))


def test_content_and_structure() -> None:
    records = parse(
        span("1-2", claim="heading"),
        span("3-6", target='card."major_arcana.00"', key="passages.text"),
        span("7", target='card."major_arcana.00"', key="passages.x_image"),
    )
    assert records[0] == Consumed(units=(1, 2), claim="heading")
    assert records[1] == Entry(
        target='card."major_arcana.00"',
        key="passages.text",
        value="One paragraph.\n\nAnother.",
        units=(3, 4, 5, 6),
    )
    assert records[2].units == (7,)


def test_paragraphs_shape() -> None:
    (record,) = parse(span("3-5", target="group.all", key="passages.x", shape="paragraphs"))
    assert isinstance(record, Entry)
    assert record.value == ["One paragraph.", "Another."]


def test_hash_mismatch_fails_without_printing_text() -> None:
    bad = {**span("3-5", target="group.all", key="passages.text"), "sha256": "0" * 16}
    with pytest.raises(SpanError) as exc:
        parse(bad)
    assert "paragraph" not in str(exc.value).lower()
    assert "3-5" in str(exc.value)


@pytest.mark.parametrize(
    "spans",
    [
        (span("3-5", claim="a"), span("1-2", claim="b")),  # out of order
        (span("1-3", claim="a"), span("3-5", claim="b")),  # overlapping
    ],
)
def test_order_and_overlap(spans: tuple[dict[str, str], ...]) -> None:
    with pytest.raises(SpanError):
        parse(*spans)


@pytest.mark.parametrize(
    "bad",
    [
        {"lines": "8", "sha256": "0" * 16, "claim": "past the end"},
        {"lines": "2", "sha256": "0" * 16, "claim": "blank only"},
        {"lines": "1", "sha256": "0" * 16},  # neither content nor structure
        {"lines": "1", "sha256": "0" * 16, "claim": "x", "target": "group.all", "key": "k"},
        {"lines": "1", "sha256": "0" * 8, "claim": "short hash"},
        {"lines": "1", "sha256": "0" * 16, "target": "group.all"},  # target without key
    ],
)
def test_malformed_spans_fail(bad: dict[str, str]) -> None:
    with pytest.raises(SpanError):
        parse(bad)
