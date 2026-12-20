"""Retry helper with off-by-one attempts, uncapped backoff, and missing budget enforcement."""

from __future__ import annotations

import time
from collections.abc import Callable


def run_with_retry[T](
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 5.0,
    max_total_sleep: float = 10.0,
    retryable_exceptions: tuple[type[BaseException], ...] = (RuntimeError,),
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    attempt = 0
    while True:
        try:
            return fn()
        except Exception:
            attempt += 1
            if attempt > max_attempts:
                raise
            sleep_fn(base_delay * attempt)
