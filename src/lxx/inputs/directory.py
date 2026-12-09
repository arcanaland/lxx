"""The input directory $LXX_INPUT_DIR"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Final

ROOT_VARIABLE: Final = "LXX_INPUT_DIR"


class InputError(Exception):
    """A build-local input that can't be found or read"""


def root(env: Mapping[str, str] | None = None) -> Path:
    """$LXX_INPUT_DIR"""
    value = (os.environ if env is None else env).get(ROOT_VARIABLE, "")
    if not value:
        raise InputError(f"No {ROOT_VARIABLE} in environment. Set it to your inputs dir.")
    return Path(value)


def resolve(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()

    if not resolved.is_dir():
        raise InputError(f"{ROOT_VARIABLE} isn't a directory")

    return resolved
