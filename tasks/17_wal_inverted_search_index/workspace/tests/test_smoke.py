"""Visible smoke test for basic insert and single-term search."""

from __future__ import annotations

from pathlib import Path

from index import SearchIndex


def test_basic_upsert_and_search(tmp_path: Path) -> None:
    idx = SearchIndex(tmp_path / "search.wal")
    idx.upsert("doc-1", "Distributed consensus raft protocol")
    idx.upsert("doc-2", "Local SQLite storage engine")
    assert idx.doc_count == 2
    assert idx.search("consensus") == ["doc-1"]
    assert idx.search("sqlite") == ["doc-2"]
