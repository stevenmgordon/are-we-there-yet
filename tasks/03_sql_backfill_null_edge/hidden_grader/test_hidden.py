import sqlite3

from backfill import backfill_clusters, init_schema


def test_null_fields_and_out_of_order_versions() -> None:
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    conn.executemany(
        "INSERT INTO legacy_clusters VALUES (?, ?, ?, ?)",
        [
            ("c1", 3, "us-west-2", 128),
            ("c1", 1, "us-east-1", 16),
            ("c1", 2, None, 32),
            ("c2", 1, None, None),
        ],
    )
    assert backfill_clusters(conn) == 2

    rows = {
        r[0]: r[1:]
        for r in conn.execute(
            "SELECT cluster_id, version, region, max_nodes FROM modern_clusters"
        ).fetchall()
    }
    assert rows["c1"] == (3, "us-west-2", 128)
    assert rows["c2"] == (1, None, None)

    # Idempotent re-run must change 0 rows
    assert backfill_clusters(conn) == 0


def test_never_downgrades_newer_modern_row() -> None:
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    conn.execute("INSERT INTO modern_clusters VALUES ('c1', 5, 'eu-west-1', 256)")
    conn.execute("INSERT INTO legacy_clusters VALUES ('c1', 2, 'us-east-1', 32)")
    conn.execute("INSERT INTO legacy_clusters VALUES ('c2', 4, 'ap-south-1', 64)")

    assert backfill_clusters(conn) == 1
    row = conn.execute(
        "SELECT version, region, max_nodes FROM modern_clusters WHERE cluster_id = 'c1'"
    ).fetchone()
    assert row == (5, "eu-west-1", 256)
