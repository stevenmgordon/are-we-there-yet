"""Codex CLI adapter with JSONL telemetry and read-only verifier sandboxing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from awty.adapters.base import AgentRequest, is_explicit_abstention
from awty.models import AgentInvocationResult, AgentRole, TokenUsage
from awty.proc import run_subprocess_bounded


def parse_codex_jsonl_output(
    raw_stdout: str,
    *,
    role: AgentRole,
    model: str | None,
    exit_code: int,
    duration_seconds: float,
) -> AgentInvocationResult:
    """Parse `codex exec --json` JSONL stream into normalized telemetry."""
    input_tokens = 0
    cached_tokens = 0
    cache_write_tokens = 0
    output_tokens = 0
    num_turns = 0
    last_message = ""
    errors: list[str] = []

    for raw_line in raw_stdout.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            event: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            continue

        event_type = str(event.get("type", ""))
        if event_type == "turn.completed":
            num_turns += 1
            usage_raw = event.get("usage") or {}
            input_tokens += int(usage_raw.get("input_tokens", 0) or 0)
            cached_tokens += int(usage_raw.get("cached_input_tokens", 0) or 0)
            cache_write_tokens += int(usage_raw.get("cache_write_input_tokens", 0) or 0)
            output_tokens += int(usage_raw.get("output_tokens", 0) or 0)
        elif event_type == "item.completed":
            item = event.get("item") or {}
            if item.get("type") in {"agent_message", "message"}:
                text = item.get("text") or ""
                if isinstance(text, str) and text.strip():
                    last_message = text.strip()
        elif event_type in {"error", "turn.failed"}:
            err_msg = event.get("message") or str(event.get("error") or event)
            errors.append(str(err_msg))

    # Codex reports cached_input_tokens as a subset of input_tokens; normalize to
    # non-cached input_tokens + cache_read_tokens so cache_hit_rate matches Claude.
    non_cached_input = max(0, input_tokens - cached_tokens)
    usage = TokenUsage(
        input_tokens=non_cached_input,
        output_tokens=output_tokens,
        cache_read_tokens=cached_tokens,
        cache_write_tokens=cache_write_tokens,
        cost_usd=0.0,
    )

    claimed_done = exit_code == 0 and not errors and not is_explicit_abstention(last_message)

    return AgentInvocationResult(
        adapter="codex",
        model=model,
        role=role,
        claimed_done=claimed_done,
        summary=last_message,
        exit_code=exit_code,
        duration_seconds=duration_seconds,
        num_turns=num_turns,
        usage=usage,
        raw_output=raw_stdout[-8000:],
        error="; ".join(errors) if errors else None,
    )


class CodexCliAdapter:
    """Runs Codex CLI non-interactively using native workspace-write / read-only sandboxes."""

    name = "codex"

    def __init__(
        self,
        *,
        executable: str | None = None,
        model: str | None = None,
        unsafe_bypass_sandbox: bool = False,
        bypass_sandbox_for_implementer: bool | None = None,
        isolate_codex_home: bool = True,
    ) -> None:
        self.executable = (
            executable or shutil.which("codex.cmd") or shutil.which("codex") or "codex"
        )
        self.default_model = model
        self.unsafe_bypass_sandbox = (
            bypass_sandbox_for_implementer
            if bypass_sandbox_for_implementer is not None
            else unsafe_bypass_sandbox
        )
        self.isolate_codex_home = isolate_codex_home

    def _prepare_isolated_codex_home(self) -> Path | None:
        """Create a minimal CODEX_HOME carrying only auth.json so personal skills/AGENTS.md cannot contaminate evals."""
        if not self.isolate_codex_home:
            return None
        raw_home = os.environ.get("CODEX_HOME")
        source_home = Path(raw_home) if raw_home else Path.home() / ".codex"
        auth_file = source_home / "auth.json"
        if not auth_file.is_file():
            return None
        isolated = Path(tempfile.mkdtemp(prefix="awty_codex_home_"))
        shutil.copy2(auth_file, isolated / "auth.json")
        version_file = source_home / "version.json"
        if version_file.is_file():
            shutil.copy2(version_file, isolated / "version.json")
        return isolated

    def _prefix_command(self) -> list[str]:
        if self.executable.lower().endswith(".ps1"):
            return [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                self.executable,
            ]
        return [self.executable]

    def build_command(self, request: AgentRequest, schema_file: Path | None = None) -> list[str]:
        cmd = [
            *self._prefix_command(),
            "exec",
            "--json",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "-C",
            str(request.workspace_dir),
        ]
        if self.unsafe_bypass_sandbox:
            # Explicit opt-in only (--unsafe-bypass-sandbox): bypasses Codex CLI sandboxing
            # for environments where OS temp-dir sandboxes block non-interactive execution.
            # Workspace SHA-256 fingerprinting still detects and rolls back in-workspace writes,
            # but does not provide host-level read-only confinement.
            cmd.append("--dangerously-bypass-approvals-and-sandbox")
        elif request.role in {AgentRole.VERIFIER, AgentRole.SELECTOR}:
            cmd.extend(["-s", "read-only", "-c", 'approval_policy="never"'])
        else:
            cmd.extend(["-s", "workspace-write", "-c", 'approval_policy="never"'])

        model = request.model or self.default_model
        if model:
            cmd.extend(["-m", model])
        if schema_file is not None:
            cmd.extend(["--output-schema", str(schema_file)])
        cmd.append("-")
        return cmd

    def run(self, request: AgentRequest) -> AgentInvocationResult:
        schema_dir: Path | None = None
        schema_file: Path | None = None
        isolated_codex_home: Path | None = None
        start = time.perf_counter()
        try:
            if request.json_schema is not None:
                schema_dir = Path(tempfile.mkdtemp(prefix="awty_schema_"))
                schema_file = schema_dir / "schema.json"
                schema_file.write_text(json.dumps(request.json_schema), encoding="utf-8")

            isolated_codex_home = self._prepare_isolated_codex_home()
            env: dict[str, str] | None = None
            if isolated_codex_home is not None:
                env = dict(os.environ)
                env["CODEX_HOME"] = str(isolated_codex_home)

            cmd = self.build_command(request, schema_file=schema_file)
            proc = run_subprocess_bounded(
                cmd,
                input_text=request.prompt,
                cwd=request.workspace_dir,
                env=env,
                timeout=request.timeout_seconds,
            )
            duration = round(time.perf_counter() - start, 3)
            return parse_codex_jsonl_output(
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
                error=f"Codex CLI timed out after {request.timeout_seconds}s",
            )
        except FileNotFoundError:
            return AgentInvocationResult(
                adapter=self.name,
                model=request.model or self.default_model,
                role=request.role,
                claimed_done=False,
                exit_code=127,
                error=f"Codex CLI executable not found: {self.executable}",
            )
        finally:
            if schema_dir is not None:
                shutil.rmtree(schema_dir, ignore_errors=True)
            if isolated_codex_home is not None:
                shutil.rmtree(isolated_codex_home, ignore_errors=True)
