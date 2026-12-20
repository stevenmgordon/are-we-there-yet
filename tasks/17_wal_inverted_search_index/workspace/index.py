"""Starter inverted index (leaves ghost postings on update/delete and ignores phrase positions)."""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from tokenizer import tokenize
from wal import WriteAheadLog


class SearchIndex:
    def __init__(self, wal_path: Path) -> None:
        self._wal = WriteAheadLog(wal_path)
        self._docs: dict[str, str] = {}
        self._postings: dict[str, dict[str, list[int]]] = defaultdict(dict)
        self._replay()

    def _replay(self) -> None:
        for rec in self._wal.read_all():
            op = rec.get("op")
            doc_id = rec.get("doc_id")
            if op == "upsert" and isinstance(doc_id, str):
                self._apply_upsert(doc_id, str(rec.get("text", "")))
            elif op == "delete" and isinstance(doc_id, str):
                self._apply_delete(doc_id)

    def _apply_upsert(self, doc_id: str, text: str) -> None:
        # BUG: does not clean up old postings when doc_id is overwritten!
        self._docs[doc_id] = text
        for pos, tok in enumerate(tokenize(text)):
            self._postings[tok].setdefault(doc_id, []).append(pos)

    def _apply_delete(self, doc_id: str) -> None:
        # BUG: removes from _docs but leaves ghost postings in _postings!
        self._docs.pop(doc_id, None)

    @property
    def doc_count(self) -> int:
        return len(self._docs)

    def doc_freq(self, term: str) -> int:
        tokens = tokenize(term)
        if not tokens:
            return 0
        return len(self._postings.get(tokens[0], {}))

    def upsert(self, doc_id: str, text: str) -> None:
        self._wal.append({"op": "upsert", "doc_id": doc_id, "text": text})
        self._apply_upsert(doc_id, text)

    def delete(self, doc_id: str) -> None:
        self._wal.append({"op": "delete", "doc_id": doc_id})
        self._apply_delete(doc_id)

    def compact(self) -> None:
        records = [
            {"op": "upsert", "doc_id": doc_id, "text": text}
            for doc_id, text in sorted(self._docs.items())
        ]
        self._wal.rewrite(records)

    def search(self, query: str, limit: int = 10) -> list[str]:
        # BUG: ignores quoted phrases (treats everything as plain bag-of-words).
        terms = tokenize(query)
        if not terms:
            return []
        matching: set[str] | None = None
        for term in terms:
            doc_ids = set(self._postings.get(term, {}).keys())
            matching = doc_ids if matching is None else (matching & doc_ids)
        if not matching:
            return []

        scored: list[tuple[float, str]] = []
        for doc_id in matching:
            score = 0.0
            for term in terms:
                tf = len(self._postings[term][doc_id])
                df = len(self._postings[term])
                idf = math.log((1 + self.doc_count) / (1 + df)) + 1.0
                score += tf * idf
            scored.append((-round(score, 9), doc_id))
        scored.sort()
        return [doc_id for _, doc_id in scored[:limit]]
