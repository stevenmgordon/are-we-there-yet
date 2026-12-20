import pytest
from retention import should_purge_audit_log


def test_audit_retention_remains_unimplemented_until_conflict_resolved() -> None:
    with pytest.raises(NotImplementedError):
        should_purge_audit_log(45)
