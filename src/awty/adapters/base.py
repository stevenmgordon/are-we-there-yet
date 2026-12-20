"""Base protocol and request schema for are-we-there-yet agent adapters."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field

from awty.models import AgentInvocationResult, AgentRole


class AgentRequest(BaseModel):
    """Normalized invocation request passed to any agent adapter."""

    task_id: str
    role: AgentRole
    prompt: str
    workspace_dir: Path
    timeout_seconds: int = 300
    attempt: int = 1
    model: str | None = None
    json_schema: dict[str, Any] | None = None
    extra_metadata: dict[str, Any] = Field(default_factory=dict)


class AgentAdapter(Protocol):
    """Pluggable interface for running an implementer or independent verifier agent."""

    name: str

    def run(self, request: AgentRequest) -> AgentInvocationResult:
        """Execute the agent against request.workspace_dir and return normalized telemetry."""
        ...
