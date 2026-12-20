"""Visible smoke test for basic fresh cache hit behavior."""

from __future__ import annotations

import asyncio

from cache import SingleFlightCache


def test_basic_fresh_hit() -> None:
    async def scenario() -> None:
        now = 100.0
        calls = 0

        async def loader(key: str) -> str:
            nonlocal calls
            calls += 1
            return f"val:{key}:{calls}"

        cache = SingleFlightCache(ttl=10.0, stale_window=5.0, clock=lambda: now)
        assert await cache.get_or_load("k1", loader) == "val:k1:1"
        now = 105.0
        assert await cache.get_or_load("k1", loader) == "val:k1:1"
        assert calls == 1
        await cache.close()

    asyncio.run(scenario())
