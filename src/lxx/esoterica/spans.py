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
from typing import Annotated, Literal

from esoterica_corpus.input import InputText, parse_range
from esoterica_corpus.manifest import ManifestError, Mapping
from esoterica_corpus.records import Consumed, Entry, Record
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

HASH_LENGTH = 16

LINES = r"^[1-9][0-9]*(-[1-9][0-9]*)?$"
TRUNCATED = rf"^[0-9a-f]{{{HASH_LENGTH}}}$"


class SpanError(ManifestError):
    pass


class Span(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    lines: Annotated[str, Field(pattern=LINES)]
    sha256: Annotated[str, Field(pattern=TRUNCATED)]
    target: str | None = None
    key: str | None = None
    claim: str | None = None
    # A passage is one string by default. "paragraphs" keeps each line apart,
    # as an array, for keys whose value the spec allows to be one.
    shape: Literal["string", "paragraphs"] = "string"

    @model_validator(mode="after")
    def content_or_structure(self) -> Span:
        content = self.target is not None and self.key is not None
        structure = self.claim is not None
        if content == structure or (self.target is None) != (self.key is None):
            raise ValueError("a span has either `target` and `key`, or `claim`")
        if structure and self.shape != "string":
            raise ValueError("a structure span has no shape")
        return self


class Spans(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    span: Annotated[list[Span], Field(min_length=1)]


def selected(text: InputText, lines: str) -> tuple[tuple[int, ...], tuple[str, ...]]:
    """Every line a range names, as units, and the text of its non-blank ones."""
    numbers = parse_range(lines)
    if numbers[0] > numbers[-1]:
        raise SpanError(f"span {lines}: the range runs backwards")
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


def load(mapping: Mapping) -> Spans:
    try:
        return Spans.model_validate(mapping.raw.get("spans", {}))
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise SpanError(f"mapping.toml [spans]: {problems}") from exc


class SpanParser:
    def parse(self, text: InputText, mapping: Mapping) -> Iterator[Record]:
        previous = 0
        for span in load(mapping).span:
            units, paragraphs = selected(text, span.lines)
            if units[0] <= previous:
                raise SpanError(f"span {span.lines} is out of order or overlaps the one before")
            previous = units[-1]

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
