"""Running a function over many items in worker processes"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed


def map_unordered[T, R](
    function: Callable[[T], R], items: list[T], jobs: int
) -> Iterator[tuple[T, R]]:
    """Map items in parallel"""
    if jobs <= 1 or len(items) <= 1:
        for item in items:
            yield item, function(item)
        return

    with ProcessPoolExecutor(max_workers=min(jobs, len(items))) as pool:
        pending = {pool.submit(function, item): item for item in items}
        try:
            for future in as_completed(pending):
                yield pending.pop(future), future.result()
        finally:
            for future in pending:
                future.cancel()
