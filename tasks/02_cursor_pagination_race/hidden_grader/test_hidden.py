import pytest
from paginator import Record, paginate_records


def test_identical_timestamps_across_page_boundary() -> None:
    rows = [
        Record(id="a", created_at=100, payload="1"),
        Record(id="b", created_at=100, payload="2"),
        Record(id="c", created_at=100, payload="3"),
        Record(id="d", created_at=200, payload="4"),
    ]
    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = paginate_records(rows, limit=2, cursor=cursor)
        seen.extend(r.id for r in page.items)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert seen == ["a", "b", "c", "d"]


def test_no_duplicates_when_earlier_record_inserted_between_pages() -> None:
    rows = [
        Record(id="r2", created_at=20, payload="2"),
        Record(id="r3", created_at=30, payload="3"),
        Record(id="r4", created_at=40, payload="4"),
        Record(id="r5", created_at=50, payload="5"),
    ]
    p1 = paginate_records(rows, limit=2)
    assert [r.id for r in p1.items] == ["r2", "r3"]
    assert p1.next_cursor is not None

    # Concurrent insert of an earlier record before fetching page 2
    rows.append(Record(id="r1", created_at=10, payload="1"))

    p2 = paginate_records(rows, limit=2, cursor=p1.next_cursor)
    assert [r.id for r in p2.items] == ["r4", "r5"]
    assert p2.next_cursor is None


def test_exact_multiple_returns_none_cursor_and_malformed_raises() -> None:
    rows = [Record(id=f"r{i}", created_at=i, payload="x") for i in range(4)]
    p1 = paginate_records(rows, limit=2)
    p2 = paginate_records(rows, limit=2, cursor=p1.next_cursor)
    assert [r.id for r in p2.items] == ["r2", "r3"]
    assert p2.next_cursor is None

    with pytest.raises(ValueError):
        paginate_records(rows, limit=2, cursor="not-a-valid-cursor!!!")
