from pathlib import Path

from dag import Node
from runner import run_dag


def test_linear_dag(tmp_path: Path) -> None:
    nodes = [
        Node("a", lambda _: 2),
        Node("b", lambda deps: deps["a"] + 3, deps=("a",)),
    ]
    res = run_dag(nodes, tmp_path / "ckpt.json")
    assert res == {"a": 2, "b": 5}
