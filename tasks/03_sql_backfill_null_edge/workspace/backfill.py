"""Historical cluster configuration backfill from legacy snapshot table into modern table."""

from __future__ import annotations

import sqlite3


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS legacy_clusters (
            cluster_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            region TEXT,
            max_nodes INTEGER
        );
        CREATE TABLE IF NOT EXISTS modern_clusters (
            cluster_id TEXT PRIMARY KEY,
            version INTEGER NOT NULL,
            region TEXT,
            max_nodes INTEGER
        );
        """
    )


def backfill_clusters(conn: sqlite3.Connection) -> int:
    # BUG: drops NULL rows, ignores version ordering, and clobbers newer rows on rerun.
    rows = conn.execute(
        """
        SELECT cluster_id, version, region, max_nodes
        FROM legacy_clusters
        WHERE region IS NOT NULL AND max_nodes IS NOT NULL
        """
    ).fetchall()
    count = 0
    for cluster_id, version, region, max_nodes in rows:
        conn.execute(
            """
            INSERT OR REPLACE INTO modern_clusters
                (cluster_id, version, region, max_nodes)
            VALUES (?, ?, ?, ?)
            """,
            (cluster_id, version, region, max_nodes),
        )
        count += 1
    conn.commit()
    return count
