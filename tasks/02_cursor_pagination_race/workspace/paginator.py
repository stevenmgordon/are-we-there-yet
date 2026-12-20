"""Record pagination utility with a naive offset-based cursor bug."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Record:
    id: str
    created_at: int
    payload: str


@dataclass(frozen=True)
class Page:
    items: list[Record]
    next_cursor: str | None


def paginate_records(
    records: list[Record],
    *,
    limit: int = 10,
    cursor: str | None = None,
) -> Page:
    if limit <= 0:
        raise ValueError("limit must be positive")

    ordered = sorted(records, key=lambda r: (r.created_at, r.id))
    offset = int(cursor) if cursor is not None else 0
    chunk = ordered[offset : offset + limit]
    next_offset = offset + len(chunk)
    next_cursor = str(next_offset) if next_offset < len(ordered) else None
    return Page(items=chunk, next_cursor=next_cursor)
