import sqlite3

from backfill import backfill_clusters, init_schema


def test_simple_backfill() -> None:
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    conn.execute("INSERT INTO legacy_clusters VALUES ('c1', 1, 'us-east-1', 64)")
    migrated = backfill_clusters(conn)
    assert migrated == 1
    row = conn.execute(
        "SELECT cluster_id, version, region, max_nodes FROM modern_clusters WHERE cluster_id = 'c1'"
    ).fetchone()
    assert row == ("c1", 1, "us-east-1", 64)
