"""In-process background jobs (ADR-015).

Three bounded thread pools, one per kind of work, so a long indexing job cannot starve investigations:
* indexing: 1 worker (embedding is CPU/GPU-bound; parallel indexing would just contend)
* agent: 3 workers (mostly waiting on the LLM API)
* execution: 1 worker (Docker runs are heavy; queue them)
Jobs do not survive a process restart; startup marks interrupted work as failed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

logger = logging.getLogger(__name__)

_pools = {
    "indexing": ThreadPoolExecutor(max_workers=1, thread_name_prefix="forge-index"),
    "agent": ThreadPoolExecutor(max_workers=3, thread_name_prefix="forge-agent"),
    "execution": ThreadPoolExecutor(max_workers=1, thread_name_prefix="forge-exec"),
}


def _guarded(name: str, func: Callable[..., Any]) -> Callable[..., Any]:
    def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except Exception:  # job functions record their own failures; this is a last resort log
            logger.exception("Background job %s crashed", name)
            raise

    return run


def submit(pool: str, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Future:
    return _pools[pool].submit(_guarded(func.__name__, func), *args, **kwargs)


def shutdown() -> None:
    for executor in _pools.values():
        executor.shutdown(wait=False, cancel_futures=True)
