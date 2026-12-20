"""DAG node definition and graph errors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class CycleError(ValueError):
    """Raised when a workflow DAG contains a dependency cycle."""


@dataclass(frozen=True)
class Node:
    node_id: str
    fn: Callable[[dict[str, Any]], Any]
    deps: tuple[str, ...] = field(default_factory=tuple)
