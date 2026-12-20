"""Service coordinating master org quota updates and workspace cascades."""

from __future__ import annotations

from models import AuditEntry, Organization, WorkspaceQuota
from policy import validate_clamp, workspaces_requiring_clamp
from repository import QuotaRepository


class QuotaService:
    def __init__(self, repo: QuotaRepository) -> None:
        self.repo = repo

    def get_org_snapshot(self, org_id: str) -> tuple[Organization, list[WorkspaceQuota]]:
        return self.repo.get_cached_snapshot(org_id)

    def update_master_quota(
        self, org_id: str, new_quota_units: int, *, force: bool = False
    ) -> list[AuditEntry]:
        if new_quota_units < 0:
            raise ValueError("Quota must be non-negative")

        org = self.repo.get_org(org_id)
        old_master = org.master_quota_units
        org.master_quota_units = new_quota_units
        # BUG: mutates org before validating workspaces, never invalidates cache
        self.repo.save_org(org)

        entries: list[AuditEntry] = [AuditEntry("org", org_id, old_master, new_quota_units)]

        workspaces = self.repo.list_workspaces(org_id)
        to_clamp = workspaces_requiring_clamp(workspaces, new_quota_units)
        validate_clamp(to_clamp, new_quota_units, force=force)

        for ws in to_clamp:
            old_ws_quota = ws.quota_units
            ws.quota_units = new_quota_units
            self.repo.save_workspace(ws)
            entries.append(AuditEntry("workspace", ws.workspace_id, old_ws_quota, new_quota_units))

        self.repo.audit_log.extend(entries)
        return entries
