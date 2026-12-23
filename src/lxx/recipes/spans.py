"""The files that address a text by line (spans.toml and drops.toml)"""

from __future__ import annotations

from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, ValidationError, model_validator

from lxx.recipes.toml import RecipeError, Strict, Text, fail, findings


def line_range(value: str) -> tuple[int, int]:
    """The first and last lines a range such as "3" or "12-40" names"""
    first, _, last = value.partition("-")
    return int(first), int(last or first)


def _forwards(value: str) -> str:
    first, last = line_range(value)
    if first > last:
        raise fail("the range runs backwards")
    return value


Lines = Annotated[
    str, Field(pattern=r"^[1-9][0-9]*(-[1-9][0-9]*)?$"), AfterValidator(_forwards)
]


class Span(Strict):
    """Lines that give a value to a target and key, or that a claim says are structure"""

    lines: Lines
    # The first 16 characters of the sha256 of its kept lines
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
    target: Text | None = None
    key: Text | None = None
    claim: Text | None = None
    # "paragraphs" keeps each line apart, as an array
    shape: Literal["string", "paragraphs"] = "string"

    @model_validator(mode="after")
    def _content_or_structure(self) -> Self:
        content = self.target is not None and self.key is not None
        structure = self.claim is not None

        if content == structure or (self.target is None) != (self.key is None):
            raise fail("a span has either target and key, or claim")

        if structure and "shape" in self.model_fields_set:
            raise fail("only a span with a target has a shape", ("shape",))

        return self


class SpanList(Strict):
    """spans.toml"""

    span: Annotated[list[Span], Field(min_length=1)]

    @model_validator(mode="after")
    def _in_text_order(self) -> Self:
        previous = 0

        for i, span in enumerate(self.span):
            first, last = line_range(span.lines)
            if first <= previous:
                raise fail("out of order, or overlaps the span before", ("span", i, "lines"))
            previous = last

        return self


class LineDrop(Strict):
    lines: Lines
    reason: Text


class DropList(Strict):
    """drops.toml"""

    # `schema` is a deprecated method of pydantic's BaseModel
    version: Annotated[Literal[1], Field(alias="schema")]
    drop: list[LineDrop] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_overlap(self) -> Self:
        ranges = sorted((line_range(drop.lines), i) for i, drop in enumerate(self.drop))

        for ((_, last), i), ((first, _), j) in pairwise(ranges):
            if first <= last:
                raise fail(f"overlaps drop[{i}]", ("drop", j, "lines"))

        return self


def parse_line_file[M: (SpanList, DropList)](
    model: type[M], data: dict[str, object], file: str
) -> M:
    """Parse a span or drop file read from TOML"""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise RecipeError(findings(exc, file)) from None
