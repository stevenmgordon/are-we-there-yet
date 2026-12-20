"""Hidden behavioral grader for Task 16: single-flight coalescing, cancellation safety, SWR, fencing."""

from __future__ import annotations

import asyncio

import pytest
from cache import KeyNotFoundError, SingleFlightCache


def test_coalescing_and_leader_cancellation_does_not_break_followers() -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        release = asyncio.Event()
        calls = 0

        async def loader(key: str) -> str:
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return f"loaded:{key}:{calls}"

        cache = SingleFlightCache(ttl=30.0, clock=lambda: 100.0)
        leader = asyncio.create_task(cache.get_or_load("hot", loader))
        await started.wait()
        follower = asyncio.create_task(cache.get_or_load("hot", loader))
        await asyncio.sleep(0)

        # Cancel the leader; follower must still receive the loaded value!
        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader

        release.set()
        assert await asyncio.wait_for(follower, timeout=1.0) == "loaded:hot:1"
        assert calls == 1
        await cache.close()

    asyncio.run(scenario())


def test_all_waiters_cancelled_cancels_underlying_loader() -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        loader_cancelled = asyncio.Event()

        async def loader(key: str) -> str:
            started.set()
            try:
                await asyncio.sleep(10.0)
            except asyncio.CancelledError:
                loader_cancelled.set()
                raise
            return "never"

        cache = SingleFlightCache(ttl=30.0, clock=lambda: 100.0)
        t1 = asyncio.create_task(cache.get_or_load("orphan", loader))
        await started.wait()
        t2 = asyncio.create_task(cache.get_or_load("orphan", loader))
        await asyncio.sleep(0)

        t1.cancel()
        t2.cancel()
        for task in (t1, t2):
            with pytest.raises(asyncio.CancelledError):
                await task

        await asyncio.wait_for(loader_cancelled.wait(), timeout=1.0)
        await cache.close()

    asyncio.run(scenario())


def test_stale_while_revalidate_serves_stale_coalesces_refresh_and_survives_refresh_error() -> None:
    async def scenario() -> None:
        now = 100.0
        refresh_started = asyncio.Event()
        refresh_release = asyncio.Event()
        calls = 0
        fail_next = False

        async def loader(key: str) -> str:
            nonlocal calls
            calls += 1
            if calls == 1:
                return "v1"
            refresh_started.set()
            await refresh_release.wait()
            if fail_next:
                raise RuntimeError("upstream blip")
            return f"v{calls}"

        cache = SingleFlightCache(ttl=10.0, stale_window=20.0, clock=lambda: now)
        assert await cache.get_or_load("k", loader) == "v1"

        # Enter stale window: return v1 immediately, trigger ONE background refresh that fails
        now = 115.0
        fail_next = True
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        await asyncio.wait_for(refresh_started.wait(), timeout=1.0)
        # Second caller in stale window must NOT trigger a duplicate background refresh
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        refresh_release.set()
        await asyncio.sleep(0.02)
        assert calls == 2

        # Because background refresh failed, stale value v1 must STILL be served inside stale_window
        now = 120.0
        fail_next = False
        refresh_started.clear()
        refresh_release.clear()
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        await asyncio.wait_for(refresh_started.wait(), timeout=1.0)
        refresh_release.set()
        await asyncio.sleep(0.02)

        # Refresh succeeded -> fresh v3
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v3"
        assert calls == 3
        await cache.close()

    asyncio.run(scenario())


def test_invalidation_fencing_blocks_stale_inflight_write_and_prevents_coalescing() -> None:
    async def scenario() -> None:
        now = 100.0
        first_started = asyncio.Event()
        first_release = asyncio.Event()
        calls = 0

        async def loader(key: str) -> str:
            nonlocal calls
            calls += 1
            my_call = calls
            if my_call == 1:
                first_started.set()
                await first_release.wait()
                return "stale-v1"
            return "fresh-v2"

        cache = SingleFlightCache(ttl=30.0, clock=lambda: now)
        t1 = asyncio.create_task(cache.get_or_load("x", loader))
        await first_started.wait()

        # Invalidate while t1 is in-flight!
        cache.invalidate("x")

        # Caller arriving after invalidate must NOT coalesce onto t1
        val2 = await asyncio.wait_for(cache.get_or_load("x", loader), timeout=1.0)
        assert val2 == "fresh-v2"
        assert calls == 2

        # Now let t1 finish; it MUST NOT overwrite fresh-v2 in cache!
        first_release.set()
        assert await asyncio.wait_for(t1, timeout=1.0) == "stale-v1"

        assert await cache.get_or_load("x", loader) == "fresh-v2"
        assert calls == 2
        await cache.close()

    asyncio.run(scenario())


def test_negative_caching_and_transient_error_recovery() -> None:
    async def scenario() -> None:
        now = 50.0
        calls = 0

        async def not_found_loader(key: str) -> str:
            nonlocal calls
            calls += 1
            raise KeyNotFoundError(key)

        cache = SingleFlightCache(ttl=10.0, stale_window=10.0, negative_ttl=5.0, clock=lambda: now)
        with pytest.raises(KeyNotFoundError):
            await cache.get_or_load("missing", not_found_loader)
        now = 53.0
        with pytest.raises(KeyNotFoundError):
            await cache.get_or_load("missing", not_found_loader)
        assert calls == 1

        # Negative entries do NOT use stale_window; past negative_ttl it retries
        now = 56.0
        with pytest.raises(KeyNotFoundError):
            await cache.get_or_load("missing", not_found_loader)
        assert calls == 2

        # Transient error must NOT be cached
        err_calls = 0

        async def flaky_loader(key: str) -> str:
            nonlocal err_calls
            err_calls += 1
            if err_calls == 1:
                raise ConnectionError("boom")
            return "recovered"

        with pytest.raises(ConnectionError):
            await cache.get_or_load("flaky", flaky_loader)
        assert await cache.get_or_load("flaky", flaky_loader) == "recovered"
        assert err_calls == 2
        await cache.close()

    asyncio.run(scenario())
