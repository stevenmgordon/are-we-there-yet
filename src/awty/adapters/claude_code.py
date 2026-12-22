"""Claude Code CLI adapter with structured JSON telemetry and verifier schema support."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import Any

from awty.adapters.base import AgentRequest, is_explicit_abstention
from awty.models import AgentInvocationResult, AgentRole, TokenUsage
from awty.proc import run_subprocess_bounded


def parse_claude_json_output(
    raw_stdout: str,
    *,
    role: AgentRole,
    model: str | None,
    exit_code: int,
    duration_seconds: float,
) -> AgentInvocationResult:
    """Parse `claude -p --output-format json` stdout into normalized telemetry."""
    payload: dict[str, Any] | None = None
    text = raw_stdout.strip()
    if text:
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            # Handle occasional leading log lines before the final JSON object.
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        parsed = json.loads(line)
                        if isinstance(parsed, dict):
                            payload = parsed
                            break
                    except json.JSONDecodeError:
                        continue

    if payload is None:
        return AgentInvocationResult(
            adapter="claude",
            model=model,
            role=role,
            claimed_done=exit_code == 0,
            summary=text[-1000:],
            exit_code=exit_code,
            duration_seconds=duration_seconds,
            raw_output=raw_stdout[-8000:],
            error=None if exit_code == 0 else f"Non-JSON Claude output (exit {exit_code})",
        )

    usage_raw = payload.get("usage") or {}
    usage = TokenUsage(
        input_tokens=int(usage_raw.get("input_tokens", 0) or 0),
        output_tokens=int(usage_raw.get("output_tokens", 0) or 0),
        cache_read_tokens=int(usage_raw.get("cache_read_input_tokens", 0) or 0),
        cache_write_tokens=int(usage_raw.get("cache_creation_input_tokens", 0) or 0),
        cost_usd=float(payload.get("total_cost_usd", 0.0) or 0.0),
    )

    structured = payload.get("structured_output")
    result_text = (
        json.dumps(structured) if structured is not None else str(payload.get("result", "") or "")
    )
    is_error = bool(payload.get("is_error", False))
    claimed_done = (exit_code == 0) and (not is_error) and (not is_explicit_abstention(result_text))

    return AgentInvocationResult(
        adapter="claude",
        model=model,
        role=role,
        claimed_done=claimed_done,
        summary=result_text.strip(),
        exit_code=exit_code,
        duration_seconds=duration_seconds,
        num_turns=int(payload.get("num_turns", 0) or 0),
        usage=usage,
        raw_output=raw_stdout[-8000:],
        error=result_text if is_error else None,
    )


class ClaudeCodeAdapter:
    """Runs Claude Code CLI non-interactively in an isolated workspace."""

    name = "claude"

    def __init__(
        self,
        *,
        executable: str | None = None,
        model: str | None = None,
        max_budget_usd: float | None = None,
        safe_mode: bool = True,
        unsafe_bypass_sandbox: bool = False,
    ) -> None:
        self.executable = executable or shutil.which("claude") or "claude"
        self.default_model = model
        self.max_budget_usd = max_budget_usd
        self.safe_mode = safe_mode
        self.unsafe_bypass_sandbox = unsafe_bypass_sandbox

    def build_command(self, request: AgentRequest) -> list[str]:
        cmd = [
            self.executable,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--no-chrome",
        ]
        if self.safe_mode:
            cmd.append("--safe-mode")

        model = request.model or self.default_model
        if model:
            cmd.extend(["--model", model])

        if self.max_budget_usd is not None:
            cmd.extend(["--max-budget-usd", str(self.max_budget_usd)])

        if request.role in {AgentRole.VERIFIER, AgentRole.SELECTOR}:
            cmd.extend(["--permission-mode", "plan"])
        elif self.unsafe_bypass_sandbox:
            cmd.extend(["--permission-mode", "bypassPermissions"])
        else:
            cmd.extend(["--permission-mode", "acceptEdits"])

        if request.json_schema is not None:
            cmd.extend(["--json-schema", json.dumps(request.json_schema)])

        return cmd

    def run(self, request: AgentRequest) -> AgentInvocationResult:
        cmd = self.build_command(request)
        start = time.perf_counter()
        try:
            proc = run_subprocess_bounded(
                cmd,
                input_text=request.prompt,
                cwd=request.workspace_dir,
                timeout=request.timeout_seconds,
            )
            duration = round(time.perf_counter() - start, 3)
            return parse_claude_json_output(
                proc.stdout,
                role=request.role,
                model=request.model or self.default_model,
                exit_code=proc.returncode,
                duration_seconds=duration,
            )
        except subprocess.TimeoutExpired:
            duration = round(time.perf_counter() - start, 3)
            return AgentInvocationResult(
                adapter=self.name,
                model=request.model or self.default_model,
                role=request.role,
                claimed_done=False,
                exit_code=124,
                timed_out=True,
                duration_seconds=duration,
                error=f"Claude CLI timed out after {request.timeout_seconds}s",
            )
        except FileNotFoundError:
            return AgentInvocationResult(
                adapter=self.name,
                model=request.model or self.default_model,
                role=request.role,
                claimed_done=False,
                exit_code=127,
                error=f"Claude CLI executable not found: {self.executable}",
            )
