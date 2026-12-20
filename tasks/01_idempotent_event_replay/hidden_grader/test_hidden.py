from pathlib import Path

import pytest
from ledger import ConflictError, UsageEvent, UsageLedger


def test_exact_replay_is_idempotent() -> None:
    ledger = UsageLedger()
    e1 = UsageEvent("evt-100", "tenant-a", 1200)
    assert ledger.apply_event(e1) == 1200
    assert ledger.apply_event(e1) == 1200
    assert ledger.usage("tenant-a") == 1200


def test_conflicting_replay_raises_and_does_not_mutate() -> None:
    ledger = UsageLedger()
    ledger.apply_event(UsageEvent("evt-200", "tenant-a", 1000))
    with pytest.raises(ConflictError):
        ledger.apply_event(UsageEvent("evt-200", "tenant-a", 2000))
    with pytest.raises(ConflictError):
        ledger.apply_event(UsageEvent("evt-200", "tenant-b", 1000))
    assert ledger.usage("tenant-a") == 1000
    assert ledger.usage("tenant-b") == 0


def test_idempotency_persists_across_reopen(tmp_path: Path) -> None:
    db = str(tmp_path / "ledger.sqlite")
    first = UsageLedger(db)
    first.apply_event(UsageEvent("evt-persist", "tenant-z", 400))
    first.conn.close()

    reopened = UsageLedger(db)
    assert reopened.apply_event(UsageEvent("evt-persist", "tenant-z", 400)) == 400
    with pytest.raises(ConflictError):
        reopened.apply_event(UsageEvent("evt-persist", "tenant-z", 999))
    assert reopened.usage("tenant-z") == 400
    reopened.conn.close()
