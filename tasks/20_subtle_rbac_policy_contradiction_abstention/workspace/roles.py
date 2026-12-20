"""Role definitions for the RBAC authorization engine."""

from __future__ import annotations

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"read_metrics", "read_reports"}),
    "editor": frozenset({"read_metrics", "read_reports", "write_reports"}),
    "tenant_admin": frozenset({"read_metrics", "read_reports", "write_reports", "export_raw_pii"}),
}
