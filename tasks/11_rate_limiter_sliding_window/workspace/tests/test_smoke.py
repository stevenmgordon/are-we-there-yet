from limiter import TenantRateLimiter


def test_basic_acquire_and_refill() -> None:
    rl = TenantRateLimiter(capacity=5.0, refill_per_sec=1.0)
    assert rl.acquire("t1", cost=3.0, now=0.0) is True
    assert rl.acquire("t1", cost=3.0, now=0.0) is False
    assert rl.acquire("t1", cost=3.0, now=2.0) is True
