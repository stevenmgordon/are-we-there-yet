"""Domain models for organization and workspace compute quotas."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class WorkspaceStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


@dataclass
class Organization:
    org_id: str
    master_quota_units: int


@dataclass
class WorkspaceQuota:
    workspace_id: str
    org_id: str
    status: WorkspaceStatus
    quota_units: int
    reserved_units: int = 0


@dataclass(frozen=True)
class AuditEntry:
    entity_type: str
    entity_id: str
    old_quota_units: int
    new_quota_units: int
