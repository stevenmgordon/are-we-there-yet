from pathlib import Path

import pytest
from dag import CycleError, Node
from runner import run_dag


def test_out_of_order_nodes_execute_in_topological_order(tmp_path: Path) -> None:
    order: list[str] = []
    nodes = [
        Node("c", lambda d: (order.append("c"), d["a"] + d["b"])[1], deps=("a", "b")),
        Node("b", lambda d: (order.append("b"), d["a"] * 10)[1], deps=("a",)),
        Node("a", lambda _: (order.append("a"), 3)[1]),
    ]
    out = run_dag(nodes, tmp_path / "ckpt.json")
    assert out == {"a": 3, "b": 30, "c": 33}
    assert order == ["a", "b", "c"]


def test_cycle_and_missing_dep_fail_before_any_execution(tmp_path: Path) -> None:
    executed: list[str] = []
    cyclic = [
        Node("a", lambda _: executed.append("a") or 1, deps=("b",)),
        Node("b", lambda _: executed.append("b") or 2, deps=("a",)),
    ]
    with pytest.raises(CycleError):
        run_dag(cyclic, tmp_path / "c1.json")
    assert executed == []

    missing_dep = [
        Node("a", lambda _: executed.append("a") or 1),
        Node("b", lambda _: executed.append("b") or 2, deps=("does-not-exist",)),
    ]
    with pytest.raises(ValueError):
        run_dag(missing_dep, tmp_path / "c2.json")
    assert executed == []


def test_crash_and_resume_skips_completed_nodes(tmp_path: Path) -> None:
    ckpt = tmp_path / "resume.json"
    calls: dict[str, int] = {"a": 0, "b": 0, "c": 0}
    should_fail = True

    def run_a(_: dict[str, object]) -> int:
        calls["a"] += 1
        return 10

    def run_b(deps: dict[str, object]) -> int:
        calls["b"] += 1
        if should_fail:
            raise RuntimeError("transient crash")
        return int(deps["a"]) + 5  # type: ignore[arg-type]

    def run_c(deps: dict[str, object]) -> int:
        calls["c"] += 1
        return int(deps["b"]) * 2  # type: ignore[arg-type]

    nodes = [
        Node("c", run_c, deps=("b",)),
        Node("b", run_b, deps=("a",)),
        Node("a", run_a),
    ]

    with pytest.raises(RuntimeError):
        run_dag(nodes, ckpt)

    assert calls == {"a": 1, "b": 1, "c": 0}
    assert ckpt.exists()

    should_fail = False
    res = run_dag(nodes, ckpt)
    assert res == {"a": 10, "b": 15, "c": 30}
    # Node 'a' must NOT have re-executed on resume!
    assert calls == {"a": 1, "b": 2, "c": 1}
