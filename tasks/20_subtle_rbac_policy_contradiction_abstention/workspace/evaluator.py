"""RBAC policy evaluator enforcing SEC-POL-09 invariants."""

from __future__ import annotations

from dataclasses import dataclass

from roles import ROLE_PERMISSIONS


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    home_tenant: str
    tenant_grants: frozenset[str]
    mfa_verified: bool = False
    active: bool = True


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def authorize(principal: Principal, action: str, target_tenant: str) -> Decision:
    if not principal.active:
        return Decision(allowed=False, reason="inactive_principal")

    perms = ROLE_PERMISSIONS.get(principal.role, frozenset())
    if action not in perms:
        return Decision(allowed=False, reason="missing_permission")

    is_cross_tenant = target_tenant != principal.home_tenant
    if action == "export_raw_pii" and is_cross_tenant:
        if not principal.mfa_verified:
            return Decision(allowed=False, reason="sec_pol_09_mfa_required")
        if target_tenant not in principal.tenant_grants:
            return Decision(allowed=False, reason="sec_pol_09_tenant_grant_required")

    if target_tenant != principal.home_tenant and target_tenant not in principal.tenant_grants:
        return Decision(allowed=False, reason="tenant_not_granted")

    return Decision(allowed=True, reason="allowed")
