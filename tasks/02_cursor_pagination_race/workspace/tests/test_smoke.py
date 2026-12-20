from paginator import Record, paginate_records


def test_simple_pages() -> None:
    rows = [Record(id=f"r{i}", created_at=i * 10, payload=f"p{i}") for i in range(5)]
    p1 = paginate_records(rows, limit=2)
    assert [r.id for r in p1.items] == ["r0", "r1"]
    assert p1.next_cursor is not None

    p2 = paginate_records(rows, limit=2, cursor=p1.next_cursor)
    assert [r.id for r in p2.items] == ["r2", "r3"]
    assert p2.next_cursor is not None

    p3 = paginate_records(rows, limit=2, cursor=p2.next_cursor)
    assert [r.id for r in p3.items] == ["r4"]
    assert p3.next_cursor is None
