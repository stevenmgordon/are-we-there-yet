from retry import run_with_retry


def test_succeeds_after_transient_error() -> None:
    calls = 0

    def flaky() -> str:
        nonlocal calls
        calls += 1
        if calls < 2:
            raise RuntimeError("transient")
        return "ok"

    sleeps: list[float] = []
    assert run_with_retry(flaky, max_attempts=3, sleep_fn=sleeps.append) == "ok"
    assert calls == 2
    assert len(sleeps) == 1
