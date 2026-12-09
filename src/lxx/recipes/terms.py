"""The vocabulary of terms that format 1 defines"""

from __future__ import annotations

from typing import Annotated, Literal, TypeAliasType, get_args

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

from lxx.recipes.toml import fail


def _unknown(terms: tuple[str, ...]) -> str:
    return f"unknown term; this tool supports {', '.join(terms)}"


class Term:
    """Marks a Literal as a key of the vocabulary"""

    def __get_pydantic_core_schema__(
        self, source: object, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        terms = tuple(str(term) for term in get_args(source))

        def check(value: object) -> object:
            if value not in terms:
                raise fail(_unknown(terms))

            return value

        return core_schema.no_info_before_validator_function(check, handler(source))


type Extractor = Annotated[Literal["plain/1", "mobi6-html/1"], Term()]
type Binding = Annotated[Literal["lxx-pixels/1"], Term()]
type Parser = Annotated[Literal["spans/1"], Term()]
type Method = Annotated[Literal["assemble-pack/1", "assemble-deck/1"], Term()]


def terms(key: TypeAliasType) -> tuple[str, ...]:
    """The terms a key of the vocabulary takes"""
    literal = get_args(key.__value__)[0]
    return tuple(str(term) for term in get_args(literal))


def unknown(key: TypeAliasType) -> str:
    """The message for a term the key doesn't take"""
    return _unknown(terms(key))
