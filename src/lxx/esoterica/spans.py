"""A parser that reads a source's structure from line ranges

A span is either:
  1. content (target + key); or
  2. structure (a claim)

A span is defined by a range of lines (e.g., 12-40) and hash.
Its value is its non-blank lines, in order, joined by one blank line.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator

from esoterica_corpus.input import InputText, parse_range
from esoterica_corpus.manifest import ManifestError, Mapping
from esoterica_corpus.records import Consumed, Entry, Record
from pydantic import ValidationError

from lxx.recipes.spans import SpanList

HASH_LENGTH = 16


class SpanError(ManifestError):
    pass


def selected(text: InputText, lines: str) -> tuple[tuple[int, ...], tuple[str, ...]]:
    """Every line a range names, as units, and the text of its non-blank ones."""
    numbers = parse_range(lines)
    if numbers[-1] > len(text):
        raise SpanError(f"span {lines}: the input has {len(text)} lines")
    kept = tuple(text.line(n) for n in numbers if text.line(n).strip())
    if not kept:
        raise SpanError(f"span {lines}: every line is blank")
    return tuple(numbers), kept


def digest(paragraphs: tuple[str, ...]) -> str:
    """The truncated hash a span records: sha256 over its lines joined by "\\n"."""
    joined = "\n".join(paragraphs)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:HASH_LENGTH]


def load(mapping: Mapping) -> SpanList:
    try:
        return SpanList.model_validate(mapping.raw.get("spans", {}))
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise SpanError(f"mapping.toml [spans]: {problems}") from exc


class SpanParser:
    def parse(self, text: InputText, mapping: Mapping) -> Iterator[Record]:
        for span in load(mapping).span:
            units, paragraphs = selected(text, span.lines)
            actual = digest(paragraphs)
            if actual != span.sha256:
                raise SpanError(
                    f"span {span.lines}: recorded sha256 {span.sha256}, found {actual}. "
                    f"The canonical text moved or the span is wrong"
                )

            if span.claim is not None:
                yield Consumed(units=units, claim=span.claim)
                continue

            assert span.target is not None and span.key is not None
            value: str | list[str]
            value = list(paragraphs) if span.shape == "paragraphs" else "\n\n".join(paragraphs)
            yield Entry(target=span.target, key=span.key, value=value, units=units)
