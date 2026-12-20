"""Workflow runner with missing cycle validation and broken checkpoint resume."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from checkpoint import CheckpointStore
from dag import Node


def run_dag(nodes: list[Node], checkpoint_path: Path) -> dict[str, Any]:
    store = CheckpointStore(checkpoint_path)
    outputs: dict[str, Any] = {}
    # BUG: ignores existing checkpoint, runs in raw list order instead of topo order, no cycle check
    for node in nodes:
        dep_inputs = {d: outputs.get(d) for d in node.deps}
        outputs[node.node_id] = node.fn(dep_inputs)
    store.save(outputs)
    return outputs
