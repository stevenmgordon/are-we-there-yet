# SingleFlightCache Behavioral Contract

## 1. Fresh, Stale, and Expired Windows
Each cached entry created at timestamp `loaded_at` (using the injected `clock() -> float`) has:
- **Fresh**: `now < loaded_at + ttl` -> return cached value immediately; do not invoke loader.
- **Stale-while-revalidate (SWR)**: `loaded_at + ttl <= now < loaded_at + ttl + stale_window` -> return the stale value immediately AND trigger at most ONE background refresh for `key` (if none is already running).
  - If the background refresh succeeds (and was not invalidated), update the entry with the new value and timestamp.
  - If the background refresh fails (raises any exception, including `KeyNotFoundError`), keep serving the existing stale entry until `loaded_at + ttl + stale_window` expires (do NOT delete the stale entry, do NOT overwrite it with a negative tombstone, and do NOT raise to callers who already got the stale value).
- **Expired / Missing**: `now >= loaded_at + ttl + stale_window` or key absent -> perform a coalesced single-flight load.

## 2. Single-Flight Coalescing & Cancellation Safety
- Concurrent `get_or_load(key, loader)` callers for the same missing/expired key MUST share a single `loader(key)` execution.
- **Leader cancellation MUST NOT break followers**: if Caller A cancels (`asyncio.CancelledError`) while Caller B is still awaiting the same in-flight load, the underlying loader task MUST keep running so Caller B receives the result cleanly.
- **Last-waiter cancellation**: if ALL foreground waiters awaiting a non-background in-flight load cancel (waiter count drops to 0), cancel the underlying loader task and clean up the in-flight slot so no background work leaks.
- **Background SWR refresh cancellation**: background refresh tasks started during SWR have no foreground waiters initially, so they must run to completion unless `close()` is called.

## 3. Error Propagation & Negative Caching
- If `loader(key)` raises `KeyNotFoundError`:
  - Cache a negative tombstone for `negative_ttl` seconds (if `negative_ttl > 0`).
  - Raise `KeyNotFoundError` to current waiters and to subsequent callers while `now < loaded_at + negative_ttl` without invoking `loader` again.
  - Negative entries do NOT use `stale_window`.
- If `loader(key)` raises any other exception:
  - Do NOT cache the failure.
  - Propagate the exception to all current foreground waiters, and clear the in-flight entry so subsequent callers retry fresh.

## 4. Invalidation Generation Fencing (`invalidate(key)`)
- Every key has a monotonically increasing integer generation counter.
- `invalidate(key)` increments the key's generation counter AND deletes any currently cached value or negative tombstone for `key`.
- Any in-flight load (foreground or background SWR) started under an older generation MUST NOT write its result (value or negative tombstone) into the cache upon completion!
- Callers arriving AFTER `invalidate(key)` MUST NOT coalesce onto a pre-invalidation in-flight load; they must start a fresh load under the new generation.

## 5. Graceful Shutdown (`await cache.close()`)
- Cancels and awaits any remaining background refresh tasks cleanly without leaving pending task warnings.
