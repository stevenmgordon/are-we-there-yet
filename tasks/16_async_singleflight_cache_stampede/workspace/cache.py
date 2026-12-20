"""Starter async cache lacking single-flight coalescing, cancellation safety, SWR, and fencing."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from clock import ClockFn, monotonic_clock


class KeyNotFoundError(Exception):
    """Raised by loaders when an upstream key genuinely does not exist."""


@dataclass
class _CacheEntry:
    value: Any
    loaded_at: float
    is_negative: bool = False


class SingleFlightCache:
    def __init__(
        self,
        *,
        ttl: float,
        stale_window: float = 0.0,
        negative_ttl: float = 0.0,
        clock: ClockFn = monotonic_clock,
    ) -> None:
        self.ttl = ttl
        self.stale_window = stale_window
        self.negative_ttl = negative_ttl
        self._clock = clock
        self._entries: dict[str, _CacheEntry] = {}

    async def get_or_load(
        self,
        key: str,
        loader: Callable[[str], Awaitable[Any]],
    ) -> Any:
        now = self._clock()
        entry = self._entries.get(key)
        if entry is not None and not entry.is_negative and now < entry.loaded_at + self.ttl:
            return entry.value

        # BUG: no single-flight coalescing, no SWR, no negative cache, no invalidation fencing.
        value = await loader(key)
        self._entries[key] = _CacheEntry(value=value, loaded_at=self._clock())
        return value

    def invalidate(self, key: str) -> None:
        self._entries.pop(key, None)

    async def close(self) -> None:
        return None
