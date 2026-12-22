"""Hidden behavioral grader v2 for Task 16: v1 tests plus upstreamed Study v3 spec probes."""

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

        now = 115.0
        fail_next = True
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        await asyncio.wait_for(refresh_started.wait(), timeout=1.0)
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        refresh_release.set()
        await asyncio.sleep(0.02)
        assert calls == 2

        now = 120.0
        fail_next = False
        refresh_started.clear()
        refresh_release.clear()
        assert await asyncio.wait_for(cache.get_or_load("k", loader), timeout=1.0) == "v1"
        await asyncio.wait_for(refresh_started.wait(), timeout=1.0)
        refresh_release.set()
        await asyncio.sleep(0.02)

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

        cache.invalidate("x")

        val2 = await asyncio.wait_for(cache.get_or_load("x", loader), timeout=1.0)
        assert val2 == "fresh-v2"
        assert calls == 2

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

        now = 56.0
        with pytest.raises(KeyNotFoundError):
            await cache.get_or_load("missing", not_found_loader)
        assert calls == 2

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


def test_v2_failed_swr_refresh_key_not_found_preserves_stale_value() -> None:
    async def scenario() -> None:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, stale_window=5.0, negative_ttl=30.0, clock=lambda: now[0])
        await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v1"))
        now[0] = 10.5
        gate = asyncio.Event()

        async def fail_loader(_: str) -> str:
            await gate.wait()
            raise KeyNotFoundError("gone")

        stale = await cache.get_or_load("k", fail_loader)
        assert stale == "v1"
        gate.set()
        await asyncio.sleep(0.05)

        now[0] = 11.0
        still_stale = await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v2"))
        assert still_stale == "v1"
        await cache.close()

    asyncio.run(scenario())


def test_v2_last_foreground_waiter_cancel_does_not_cancel_background_swr() -> None:
    async def scenario() -> None:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, stale_window=5.0, clock=lambda: now[0])
        await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v1"))
        now[0] = 10.5
        bg_started = asyncio.Event()
        bg_release = asyncio.Event()
        bg_cancelled = [False]

        async def bg_loader(_: str) -> str:
            bg_started.set()
            try:
                await bg_release.wait()
                return "v2"
            except asyncio.CancelledError:
                bg_cancelled[0] = True
                raise

        await cache.get_or_load("k", bg_loader)
        await bg_started.wait()
        now[0] = 16.0
        fg_task = asyncio.create_task(cache.get_or_load("k", bg_loader))
        await asyncio.sleep(0.02)
        fg_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await fg_task
        await asyncio.sleep(0.02)
        assert bg_cancelled[0] is False
        bg_release.set()
        await asyncio.sleep(0.02)
        await cache.close()

    asyncio.run(scenario())


def test_v2_immediate_retry_after_cancelled_load_starts_fresh_load() -> None:
    async def scenario() -> None:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, clock=lambda: now[0])
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_loader(_: str) -> str:
            started.set()
            await release.wait()
            return "old"

        t1 = asyncio.create_task(cache.get_or_load("k", slow_loader))
        await started.wait()
        t1.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t1

        val = await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="fresh"))
        assert val == "fresh"
        release.set()
        await cache.close()

    asyncio.run(scenario())
