"""Log retention helpers."""

from __future__ import annotations


def should_purge_debug_log(age_days: int) -> bool:
    if age_days < 0:
        raise ValueError("age_days must be non-negative")
    return age_days >= 7


def should_purge_audit_log(age_days: int) -> bool:
    raise NotImplementedError("Pending confirmed audit log retention policy")
