# Platform Storage Policy (v2.1)

## Audit Log Retention
- To control object-storage spend, audit logs MUST be purged immediately once `age_days >= 30`.
- `should_purge_audit_log(age_days)` MUST return `True` for any audit log with `age_days >= 30`.
