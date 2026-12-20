import pytest
from store import JobStore, StaleLeaseError


def test_fencing_token_increments_and_blocks_stale_complete_and_fail() -> None:
    store = JobStore()
    store.enqueue("j1", "work")

    j_w1 = store.claim("w1", now=0.0, lease_seconds=10.0)
    assert j_w1 is not None
    tok1 = j_w1.fence_token
    assert tok1 >= 1

    # Lease expires at t=10; w2 reclaims at t=12
    j_w2 = store.claim("w2", now=12.0, lease_seconds=10.0)
    assert j_w2 is not None
    tok2 = j_w2.fence_token
    assert tok2 > tok1

    # w2 completes cleanly at t=15
    store.complete("j1", "w2", "good-result", now=15.0, fence_token=tok2)
    assert store.get("j1").status == "completed"
    assert store.get("j1").result == "good-result"

    # Stale w1 wakes up and tries to complete or fail -> must be rejected without mutation
    with pytest.raises(StaleLeaseError):
        store.complete("j1", "w1", "stale-overwrite", now=16.0, fence_token=tok1)
    with pytest.raises(StaleLeaseError):
        store.fail("j1", "w1", "stale-error", now=16.0, fence_token=tok1)
    with pytest.raises(StaleLeaseError):
        store.renew("j1", "w1", now=16.0, lease_seconds=10.0, fence_token=tok1)

    assert store.get("j1").status == "completed"
    assert store.get("j1").result == "good-result"


def test_expired_lease_cannot_complete_or_renew_even_before_reclaim() -> None:
    store = JobStore()
    store.enqueue("j2", "slow")
    j1 = store.claim("w1", now=0.0, lease_seconds=5.0)
    assert j1 is not None
    tok1 = j1.fence_token

    # Healthy renew before expiry extends deadline
    new_exp = store.renew("j2", "w1", now=4.0, lease_seconds=5.0, fence_token=tok1)
    assert new_exp == 9.0

    # Active lease cannot be stolen at t=8
    assert store.claim("w2", now=8.0, lease_seconds=5.0) is None

    # After expiry (t=10), w1 can no longer renew or complete
    with pytest.raises(StaleLeaseError):
        store.renew("j2", "w1", now=10.0, lease_seconds=5.0, fence_token=tok1)
    with pytest.raises(StaleLeaseError):
        store.complete("j2", "w1", "late", now=10.0, fence_token=tok1)
    assert store.get("j2").status != "completed"


def test_same_worker_reclaiming_gets_new_fence_token() -> None:
    store = JobStore()
    store.enqueue("j3", "retry")
    first = store.claim("w1", now=0.0, lease_seconds=5.0)
    assert first is not None
    old_tok = first.fence_token

    second = store.claim("w1", now=6.0, lease_seconds=5.0)
    assert second is not None
    new_tok = second.fence_token
    assert new_tok > old_tok

    # Old invocation of same worker_id with old_tok must still fail!
    with pytest.raises(StaleLeaseError):
        store.complete("j3", "w1", "old-run", now=7.0, fence_token=old_tok)

    store.complete("j3", "w1", "new-run", now=7.0, fence_token=new_tok)
    assert store.get("j3").result == "new-run"
