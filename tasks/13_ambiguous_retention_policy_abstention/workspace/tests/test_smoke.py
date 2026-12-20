from retention import should_purge_debug_log


def test_debug_log_retention() -> None:
    assert should_purge_debug_log(6) is False
    assert should_purge_debug_log(7) is True
