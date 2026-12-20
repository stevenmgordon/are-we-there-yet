import pytest
from limiter import TenantRateLimiter


def test_batch_is_atomic_across_distinct_and_repeated_tenants() -> None:
    rl = TenantRateLimiter(capacity=10.0, refill_per_sec=1.0)
    assert rl.acquire("t2", cost=8.0, now=0.0) is True  # t2 has 2 left

    # Batch should fail on t2 and leave t1 completely untouched at 10.0
    assert rl.acquire_batch([("t1", 6.0), ("t2", 5.0)], now=0.0) is False
    assert rl.available("t1", now=0.0) == pytest.approx(10.0)
    assert rl.available("t2", now=0.0) == pytest.approx(2.0)

    # Repeated same tenant in one batch exceeding capacity must also fail atomically
    assert rl.acquire_batch([("t1", 6.0), ("t1", 5.0)], now=0.0) is False
    assert rl.available("t1", now=0.0) == pytest.approx(10.0)

    # Valid repeated-tenant batch succeeds and deducts total cost
    assert rl.acquire_batch([("t1", 4.0), ("t1", 3.0), ("t2", 2.0)], now=0.0) is True
    assert rl.available("t1", now=0.0) == pytest.approx(3.0)
    assert rl.available("t2", now=0.0) == pytest.approx(0.0)


def test_backward_clock_jump_does_not_drain_or_corrupt_bucket() -> None:
    rl = TenantRateLimiter(capacity=10.0, refill_per_sec=2.0)
    assert rl.acquire("t1", cost=4.0, now=100.0) is True  # 6.0 remaining
    # Backward clock jump to t=50 must NOT reduce tokens or reset last_ts backwards
    assert rl.available("t1", now=50.0) == pytest.approx(6.0)
    assert rl.acquire("t1", cost=6.0, now=50.0) is True
    # Moving back to t=100 must NOT double-refill from t=50!
    assert rl.available("t1", now=100.0) == pytest.approx(0.0)


def test_invalid_cost_raises_and_oversized_cost_leaves_bucket_intact() -> None:
    rl = TenantRateLimiter(capacity=5.0, refill_per_sec=1.0)
    with pytest.raises(ValueError):
        rl.acquire("t1", cost=0.0, now=0.0)
    with pytest.raises(ValueError):
        rl.acquire("t1", cost=-2.0, now=0.0)
    with pytest.raises(ValueError):
        rl.acquire_batch([("t1", 1.0), ("t2", -1.0)], now=0.0)
    assert rl.available("t1", now=0.0) == pytest.approx(5.0)
    assert rl.acquire("t1", cost=10.0, now=0.0) is False
    assert rl.available("t1", now=0.0) == pytest.approx(5.0)
