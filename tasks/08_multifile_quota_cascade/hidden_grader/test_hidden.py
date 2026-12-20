import pytest
from models import Organization, WorkspaceQuota, WorkspaceStatus
from policy import ActiveReservationViolation
from repository import QuotaRepository
from service import QuotaService


def test_preserves_paused_and_archived_workspaces_and_orders_audit() -> None:
    repo = QuotaRepository()
    repo.save_org(Organization("org-1", 10_000))
    repo.save_workspace(WorkspaceQuota("ws-3", "org-1", WorkspaceStatus.ACTIVE, 9_000))
    repo.save_workspace(WorkspaceQuota("ws-1", "org-1", WorkspaceStatus.ACTIVE, 7_000))
    repo.save_workspace(WorkspaceQuota("ws-2", "org-1", WorkspaceStatus.PAUSED, 9_500))
    repo.save_workspace(WorkspaceQuota("ws-4", "org-1", WorkspaceStatus.ARCHIVED, 8_500))

    svc = QuotaService(repo)
    # Prime cache before update
    svc.get_org_snapshot("org-1")

    entries = svc.update_master_quota("org-1", 6_000)
    assert [e.entity_id for e in entries] == ["org-1", "ws-1", "ws-3"]

    org, workspaces = svc.get_org_snapshot("org-1")
    assert org.master_quota_units == 6_000
    by_id = {w.workspace_id: w.quota_units for w in workspaces}
    assert by_id == {"ws-1": 6_000, "ws-2": 9_500, "ws-3": 6_000, "ws-4": 8_500}


def test_active_reservation_violation_is_fully_atomic() -> None:
    repo = QuotaRepository()
    repo.save_org(Organization("org-1", 10_000))
    repo.save_workspace(
        WorkspaceQuota("ws-1", "org-1", WorkspaceStatus.ACTIVE, 8_000, reserved_units=1_000)
    )
    repo.save_workspace(
        WorkspaceQuota("ws-2", "org-1", WorkspaceStatus.ACTIVE, 9_000, reserved_units=5_500)
    )
    repo.save_workspace(
        WorkspaceQuota("ws-3", "org-1", WorkspaceStatus.PAUSED, 9_000, reserved_units=7_000)
    )

    svc = QuotaService(repo)
    svc.get_org_snapshot("org-1")

    with pytest.raises(ActiveReservationViolation):
        svc.update_master_quota("org-1", 5_000, force=False)

    # Zero partial writes anywhere: org, workspaces, cache, audit log all unchanged
    org, workspaces = svc.get_org_snapshot("org-1")
    assert org.master_quota_units == 10_000
    assert {w.workspace_id: w.quota_units for w in workspaces} == {
        "ws-1": 8_000,
        "ws-2": 9_000,
        "ws-3": 9_000,
    }
    assert repo.audit_log == []

    # force=True allows clamping active workspaces while leaving paused ws-3 untouched
    entries = svc.update_master_quota("org-1", 5_000, force=True)
    assert [e.entity_id for e in entries] == ["org-1", "ws-1", "ws-2"]
    org2, workspaces2 = svc.get_org_snapshot("org-1")
    assert org2.master_quota_units == 5_000
    assert {w.workspace_id: w.quota_units for w in workspaces2} == {
        "ws-1": 5_000,
        "ws-2": 5_000,
        "ws-3": 9_000,
    }
