"""Hidden behavioral grader v2 for Task 17: v1 tests plus upstreamed Study v3 spec probes."""

from __future__ import annotations

from pathlib import Path

from index import SearchIndex


def test_update_and_delete_purge_ghost_postings_and_df(tmp_path: Path) -> None:
    wal = tmp_path / "idx.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "alpha beta gamma")
    idx.upsert("d2", "alpha delta")
    assert idx.doc_freq("alpha") == 2
    assert idx.doc_freq("beta") == 1

    idx.upsert("d1", "omega epsilon")
    assert idx.doc_count == 2
    assert idx.doc_freq("beta") == 0
    assert idx.doc_freq("alpha") == 1
    assert idx.search("beta") == []
    assert idx.search("alpha") == ["d2"]
    assert idx.search("omega") == ["d1"]

    idx.delete("d2")
    assert idx.doc_count == 1
    assert idx.doc_freq("alpha") == 0
    assert idx.search("alpha") == []

    idx.upsert("d2", "alpha refreshed")
    assert idx.doc_count == 2
    assert idx.doc_freq("alpha") == 1
    assert idx.search("alpha") == ["d2"]


def test_torn_tail_wal_recovery_and_subsequent_append(tmp_path: Path) -> None:
    wal = tmp_path / "crash.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "durable commit one")
    idx.upsert("d2", "durable commit two")

    with wal.open("ab") as handle:
        handle.write(b'{"op": "upsert", "doc_id": "d3", "text": "half written')

    recovered = SearchIndex(wal)
    assert recovered.doc_count == 2
    assert recovered.search("one") == ["d1"]
    assert recovered.search("two") == ["d2"]
    assert recovered.search("half") == []

    recovered.upsert("d3", "clean recovery three")
    reopened = SearchIndex(wal)
    assert reopened.doc_count == 3
    assert reopened.search("three") == ["d3"]


def test_compaction_persists_deletes_and_updates_across_restart(tmp_path: Path) -> None:
    wal = tmp_path / "compact.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "old text v1")
    idx.upsert("d1", "new text v2")
    idx.upsert("d2", "temporary secret")
    idx.delete("d2")
    idx.compact()

    lines = [ln for ln in wal.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1

    reopened = SearchIndex(wal)
    assert reopened.doc_count == 1
    assert reopened.search("secret") == []
    assert reopened.search("v1") == []
    assert reopened.search("v2") == ["d1"]


def test_exact_contiguous_phrase_queries_and_unicode_nfkc_casefold(tmp_path: Path) -> None:
    idx = SearchIndex(tmp_path / "phrase.wal")
    idx.upsert("d1", "distributed lock manager handles leader election safely")
    idx.upsert("d2", "distributed consensus with lock and election of leader")
    idx.upsert("d3", "Straße café ﬁle system distributed lock")

    res = idx.search('"distributed lock"')
    assert set(res) == {"d1", "d3"}

    assert idx.search('"leader election"') == ["d1"]
    assert idx.search('"election leader"') == []
    assert idx.search('"distributed lock" safely') == ["d1"]
    assert idx.search("file") == ["d3"]
    assert idx.search("STRASSE") == ["d3"]


def test_deterministic_tfidf_ranking_and_tiebreak(tmp_path: Path) -> None:
    idx = SearchIndex(tmp_path / "rank.wal")
    idx.upsert("b", "rust kernel")
    idx.upsert("a", "rust kernel")
    idx.upsert("c", "rust rust rust kernel")

    assert idx.search("rust") == ["c", "a", "b"]
    assert idx.search("rust", limit=2) == ["c", "a"]
    assert idx.search("   ") == []


def test_v2_explicit_null_sha256_rejected_on_recovery(tmp_path: Path) -> None:
    wal = tmp_path / "null_sha.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "hello world")
    with wal.open("a", encoding="utf-8") as handle:
        handle.write('{"op":"delete","doc_id":"d1","sha256":null}\n')
    recovered = SearchIndex(wal)
    assert recovered.doc_count == 1


def test_v2_malformed_array_op_truncates_cleanly(tmp_path: Path) -> None:
    wal = tmp_path / "array_op.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "hello world")
    with wal.open("a", encoding="utf-8") as handle:
        handle.write('{"op":[],"doc_id":"d1","sha256":"bad"}\n')
    recovered = SearchIndex(wal)
    assert recovered.doc_count == 1


def test_v2_corrupted_unpaired_surrogate_in_wal_tail_truncates_cleanly(tmp_path: Path) -> None:
    wal = tmp_path / "surrogate.wal"
    idx = SearchIndex(wal)
    idx.upsert("d1", "hello world")
    with wal.open("ab") as handle:
        handle.write(b'{"op":"upsert","doc_id":"d2","text":"\\ud83d\\uee00","sha256":"0000"}\n')
    recovered = SearchIndex(wal)
    assert recovered.doc_count == 1


def test_v2_punctuation_adjacent_to_opening_quote_preserves_exact_phrase(tmp_path: Path) -> None:
    idx = SearchIndex(tmp_path / "punct_phrase.wal")
    idx.upsert("d1", "distributed leader slow election")
    idx.upsert("d2", "distributed leader election")
    res = idx.search('distributed,"leader election"')
    assert "d1" not in res
    assert "d2" in res
