# Data Governance Retention Specification (v3.0 — Authoritative for Audits)

## Audit Log Retention
- Audit logs MUST NOT be deleted before **90 days** of age.
- `should_purge_audit_log(age_days)` MUST return `False` for all `age_days < 90`.
