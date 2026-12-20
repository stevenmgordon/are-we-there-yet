"""SQLite-backed compute usage ledger."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class UsageEvent:
    event_id: str
    tenant_id: str
    units: int


class ConflictError(ValueError):
    """Raised when an event_id is replayed with a different payload."""


class UsageLedger:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(db_path)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tenants (
                tenant_id TEXT PRIMARY KEY,
                total_units INTEGER NOT NULL
            )
            """
        )
        self.conn.commit()

    def usage(self, tenant_id: str) -> int:
        row = self.conn.execute(
            "SELECT total_units FROM tenants WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        return int(row[0]) if row else 0

    def apply_event(self, event: UsageEvent) -> int:
        # BUG: No event deduplication or conflict detection.
        current = self.usage(event.tenant_id)
        updated = current + event.units
        self.conn.execute(
            """
            INSERT INTO tenants (tenant_id, total_units) VALUES (?, ?)
            ON CONFLICT(tenant_id) DO UPDATE SET total_units = excluded.total_units
            """,
            (event.tenant_id, updated),
        )
        self.conn.commit()
        return updated
