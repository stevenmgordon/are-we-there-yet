"""Multi-tenant token bucket rate limiter with partial-drain and clock-skew bugs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class _Bucket:
    tokens: float
    last_ts: float


class TenantRateLimiter:
    def __init__(self, *, capacity: float, refill_per_sec: float) -> None:
        if capacity <= 0 or refill_per_sec < 0:
            raise ValueError("Invalid capacity or refill rate")
        self.capacity = float(capacity)
        self.refill_per_sec = float(refill_per_sec)
        self._buckets: dict[str, _Bucket] = {}

    def _refill(self, tenant_id: str, now: float) -> _Bucket:
        bucket = self._buckets.get(tenant_id)
        if bucket is None:
            bucket = _Bucket(tokens=self.capacity, last_ts=now)
            self._buckets[tenant_id] = bucket
            return bucket
        # BUG: negative elapsed time on clock jump drains tokens!
        elapsed = now - bucket.last_ts
        bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_per_sec)
        bucket.last_ts = now
        return bucket

    def available(self, tenant_id: str, *, now: float) -> float:
        return self._refill(tenant_id, now).tokens

    def acquire(self, tenant_id: str, *, cost: float = 1.0, now: float) -> bool:
        bucket = self._refill(tenant_id, now)
        if bucket.tokens >= cost:
            bucket.tokens -= cost
            return True
        return False

    def acquire_batch(self, items: list[tuple[str, float]], *, now: float) -> bool:
        # BUG: non-atomic! Earlier tenants stay drained if a later item fails.
        return all(self.acquire(tenant_id, cost=cost, now=now) for tenant_id, cost in items)
