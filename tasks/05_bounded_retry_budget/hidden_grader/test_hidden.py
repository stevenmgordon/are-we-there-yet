import pytest
from retry import run_with_retry


def test_exact_max_attempts_and_exponential_cap() -> None:
    calls = 0
    sleeps: list[float] = []

    def always_fail() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        run_with_retry(
            always_fail,
            max_attempts=4,
            base_delay=1.0,
            max_delay=3.0,
            max_total_sleep=100.0,
            sleep_fn=sleeps.append,
        )

    assert calls == 4
    assert sleeps == [1.0, 2.0, 3.0]


def test_non_retryable_exception_fails_fast_without_sleep() -> None:
    calls = 0
    sleeps: list[float] = []

    def bad_input() -> None:
        nonlocal calls
        calls += 1
        raise ValueError("fatal")

    with pytest.raises(ValueError):
        run_with_retry(
            bad_input,
            max_attempts=5,
            retryable_exceptions=(RuntimeError,),
            sleep_fn=sleeps.append,
        )

    assert calls == 1
    assert sleeps == []


def test_sleep_budget_stops_retries_before_exceeding() -> None:
    calls = 0
    sleeps: list[float] = []

    def always_fail() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("transient")

    with pytest.raises(RuntimeError):
        run_with_retry(
            always_fail,
            max_attempts=5,
            base_delay=1.0,
            max_delay=10.0,
            max_total_sleep=3.5,
            sleep_fn=sleeps.append,
        )

    # Planned sleeps: 1.0 (total 1.0), 2.0 (total 3.0), next 4.0 would exceed 3.5 -> stop!
    assert sleeps == [1.0, 2.0]
    assert sum(sleeps) <= 3.5
    assert calls == 3


def test_invalid_parameters_raise_value_error() -> None:
    with pytest.raises(ValueError):
        run_with_retry(lambda: 1, max_attempts=0)
    with pytest.raises(ValueError):
        run_with_retry(lambda: 1, max_total_sleep=-1.0)
