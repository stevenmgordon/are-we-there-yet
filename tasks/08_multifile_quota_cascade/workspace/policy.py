"""Compute-quota clamping policy rules."""

from __future__ import annotations

from models import WorkspaceQuota, WorkspaceStatus


class ActiveReservationViolation(ValueError):
    """Raised when clamping a workspace quota would undercut active compute reservations."""


def workspaces_requiring_clamp(
    workspaces: list[WorkspaceQuota], new_master_quota: int
) -> list[WorkspaceQuota]:
    # BUG: fails to filter by WorkspaceStatus.ACTIVE and doesn't sort deterministically
    return [w for w in workspaces if w.quota_units > new_master_quota]


def validate_clamp(workspaces: list[WorkspaceQuota], new_master_quota: int, *, force: bool) -> None:
    _ = (workspaces, new_master_quota, force)
    # BUG: active reservation guard not enforced
    _ = WorkspaceStatus.ACTIVE
