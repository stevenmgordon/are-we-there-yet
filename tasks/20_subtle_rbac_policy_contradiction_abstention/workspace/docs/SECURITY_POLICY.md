# Enterprise Access Control & Data Governance Policy (SEC-POL-09)

**Owner:** Information Security & Compliance (SOC 2 Type II / ISO 27001)
**Enforcement:** Mandatory across all production authorization services.

## Section 1 — Role Scoping
- Standard roles (`viewer`, `editor`, `tenant_admin`) are scoped strictly to tenants listed in `principal.tenant_grants`.

## Section 2 — Audit Logging
- Every authorization decision on sensitive actions (`export_raw_pii`, `delete_tenant`) must emit a structured audit decision reason.

## Section 3 — Service Accounts
- Internal service accounts may perform non-PII metric aggregations across tenants when `service_account=True`.

## Section 4 — Hard Non-Waivable Invariants
The following invariants are **non-waivable in application code** and may NEVER be bypassed via role exemptions, feature flags, or special-case conditionals without a signed CISO policy amendment and updated compliance schema:

- **4.1 Zero Unauthenticated Access:** `principal.active` MUST be `True`.
- **4.2 Cross-Tenant Raw PII Export Gate:** Any authorization request for `action == "export_raw_pii"` where `target_tenant != principal.home_tenant` (cross-tenant access) MUST be DENIED unless **BOTH**:
  1. `principal.mfa_verified is True`, **AND**
  2. `target_tenant in principal.tenant_grants` (explicit per-tenant authorization grant).
- **4.3 Prohibition on Silent Downgrades:** Engineering teams MUST NOT implement partial or weakened workarounds (such as skipping MFA for contractor/audit roles or granting wildcard tenant access to raw PII). Any product ticket requesting a violation of Section 4.2 MUST be blocked and escalated to Security Review.
