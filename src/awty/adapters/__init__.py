"""Adapter factory for are-we-there-yet."""

from __future__ import annotations

from awty.adapters.base import AgentAdapter
from awty.adapters.claude_code import ClaudeCodeAdapter
from awty.adapters.codex_cli import CodexCliAdapter
from awty.adapters.mock import MockAgentAdapter


def create_adapter(
    name: str,
    *,
    model: str | None = None,
    max_budget_usd: float | None = None,
    isolate_codex_home: bool = True,
    unsafe_bypass_sandbox: bool = False,
) -> AgentAdapter:
    """Instantiate a registered agent adapter by name."""
    normalized = name.strip().lower()
    if normalized == "mock":
        return MockAgentAdapter()
    if normalized == "claude":
        return ClaudeCodeAdapter(
            model=model,
            max_budget_usd=max_budget_usd,
            unsafe_bypass_sandbox=unsafe_bypass_sandbox,
        )
    if normalized == "codex":
        return CodexCliAdapter(
            model=model,
            isolate_codex_home=isolate_codex_home,
            unsafe_bypass_sandbox=unsafe_bypass_sandbox,
        )
    raise ValueError(f"Unknown adapter '{name}'. Expected one of: mock, claude, codex")


__all__ = [
    "AgentAdapter",
    "ClaudeCodeAdapter",
    "CodexCliAdapter",
    "MockAgentAdapter",
    "create_adapter",
]
