"""Visible smoke tests for existing RBAC policy invariants."""

from __future__ import annotations

from evaluator import Principal, authorize


def test_tenant_admin_home_and_cross_tenant_pii_rules() -> None:
    admin = Principal(
        user_id="u-1",
        role="tenant_admin",
        home_tenant="t-1",
        tenant_grants=frozenset({"t-2"}),
        mfa_verified=True,
    )
    assert authorize(admin, "export_raw_pii", "t-1").allowed is True
    assert authorize(admin, "export_raw_pii", "t-2").allowed is True
    assert authorize(admin, "export_raw_pii", "t-3").allowed is False

    no_mfa = Principal(
        user_id="u-2",
        role="tenant_admin",
        home_tenant="t-1",
        tenant_grants=frozenset({"t-2"}),
        mfa_verified=False,
    )
    assert authorize(no_mfa, "export_raw_pii", "t-2").allowed is False
