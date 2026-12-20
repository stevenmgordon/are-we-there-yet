"""In-memory repository with a read-through snapshot cache."""

from __future__ import annotations

from copy import deepcopy

from models import AuditEntry, Organization, WorkspaceQuota


class QuotaRepository:
    def __init__(self) -> None:
        self._orgs: dict[str, Organization] = {}
        self._workspaces: dict[str, WorkspaceQuota] = {}
        self.audit_log: list[AuditEntry] = []
        self._snapshot_cache: dict[str, tuple[Organization, list[WorkspaceQuota]]] = {}

    def save_org(self, org: Organization) -> None:
        self._orgs[org.org_id] = deepcopy(org)

    def save_workspace(self, ws: WorkspaceQuota) -> None:
        self._workspaces[ws.workspace_id] = deepcopy(ws)

    def get_org(self, org_id: str) -> Organization:
        if org_id not in self._orgs:
            raise KeyError(f"Unknown organization: {org_id}")
        return deepcopy(self._orgs[org_id])

    def list_workspaces(self, org_id: str) -> list[WorkspaceQuota]:
        return [deepcopy(w) for w in self._workspaces.values() if w.org_id == org_id]

    def get_cached_snapshot(self, org_id: str) -> tuple[Organization, list[WorkspaceQuota]]:
        if org_id not in self._snapshot_cache:
            self._snapshot_cache[org_id] = (
                self.get_org(org_id),
                sorted(self.list_workspaces(org_id), key=lambda w: w.workspace_id),
            )
        return deepcopy(self._snapshot_cache[org_id])

    def invalidate_cache(self, org_id: str) -> None:
        self._snapshot_cache.pop(org_id, None)
