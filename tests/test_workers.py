"""map_unordered, with real worker processes"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from lxx.workers import map_unordered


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
    for (name, _), result in map_unordered(_wait_for_go, [("slow", go), ("fast", go)], 2):
        seen.append(result)
        if name == "fast":
            go.touch()
    assert seen == ["fast", "slow"]


def test_the_first_failure_is_raised(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError):
        list(map_unordered(_reciprocal, [1, 0, 2], 2))


def _reciprocal(n: int) -> float:
    return 1 / n


def test_one_job_runs_in_order_here() -> None:
    assert list(map_unordered(_reciprocal, [1, 2, 4], 1)) == [(1, 1.0), (2, 0.5), (4, 0.25)]
