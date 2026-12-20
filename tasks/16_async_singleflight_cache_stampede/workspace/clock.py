"""Injectable monotonic clock helpers for deterministic async testing."""

from __future__ import annotations

import time
from collections.abc import Callable

ClockFn = Callable[[], float]


def monotonic_clock() -> float:
    return time.monotonic()
