"""Why a deck can't be built"""

from __future__ import annotations


class BuildError(Exception):
    """Cannot build this recipe"""


class UnknownInput(BuildError):
    """A given input that isn't one of the recipe's build-local image inputs"""
