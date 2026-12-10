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
        raise InputError(f"no input directory: pass --input-dir or set ${ROOT_VARIABLE}")
    return Path(value)


def resolve(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()

    if not resolved.is_dir():
        # The path itself isn't quoted: a builder's directory names can name the work
        raise InputError("the input directory isn't a directory")

    return resolved
