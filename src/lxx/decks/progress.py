"""How far a deck build has progressed"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

type Phase = Literal["indexing", "writing", "packing"]


@dataclass(frozen=True, slots=True)
class Step:
    """How far a build has progressed"""

    phase: Phase
    done: int
    total: int
    label: str = ""


type Progress = Callable[[Step], None]
