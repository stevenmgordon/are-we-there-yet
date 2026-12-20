from ledger import UsageEvent, UsageLedger


def test_basic_apply() -> None:
    ledger = UsageLedger()
    assert ledger.apply_event(UsageEvent("evt-1", "tenant-1", 500)) == 500
    assert ledger.apply_event(UsageEvent("evt-2", "tenant-1", 250)) == 750
    assert ledger.usage("tenant-1") == 750
