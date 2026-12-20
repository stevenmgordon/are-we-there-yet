"""Starter WAL writer/reader (no checksums, crashes on torn tail, non-atomic compaction)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class WriteAheadLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")

    def append(self, record: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    def read_all(self) -> list[dict[str, Any]]:
        # BUG: crashes on truncated/corrupted trailing line and does not verify checksums.
        records: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            records.append(json.loads(line))
        return records

    def rewrite(self, records: list[dict[str, Any]]) -> None:
        # BUG: direct overwrite instead of atomic temp file + os.replace.
        lines = [json.dumps(r) + "\n" for r in records]
        self.path.write_text("".join(lines), encoding="utf-8")
