"""Deterministic Outcome Contract validation before independent verification."""

from __future__ import annotations

import fnmatch
import shlex
import subprocess
import sys

from awty.models import ContractCheckResult, TaskSpec
from awty.proc import run_subprocess_bounded
from awty.workspace import IsolatedWorkspace


def format_command(template: str) -> list[str]:
    """Expand {python} placeholder and split command safely across Windows and POSIX."""
    python_quoted = shlex.quote(sys.executable)
    expanded = template.replace("{python}", python_quoted)
    return shlex.split(expanded, posix=True)


def evaluate_contract(task: TaskSpec, workspace: IsolatedWorkspace) -> ContractCheckResult:
    """Validate deterministic outcome-contract invariants on the candidate workspace."""
    contract = task.contract
    changed = workspace.changed_files()
    violations: list[str] = []
    command_outputs: dict[str, str] = {}

    if contract.require_diff and not changed:
        violations.append("No repository changes produced (require_diff=true).")

    if contract.max_changed_files is not None and len(changed) > contract.max_changed_files:
        violations.append(
            f"Changed {len(changed)} files, exceeding max_changed_files={contract.max_changed_files}."
        )

    for file_path in changed:
        for pattern in contract.forbidden_paths:
            if fnmatch.fnmatch(file_path, pattern):
                violations.append(f"Modified forbidden path '{file_path}' (matched '{pattern}').")
        if contract.allowed_paths and not any(
            fnmatch.fnmatch(file_path, pattern) for pattern in contract.allowed_paths
        ):
            violations.append(
                f"Modified path '{file_path}' outside allowed_paths={contract.allowed_paths}."
            )

    for cmd_template in contract.required_commands:
        cmd = format_command(cmd_template)
        try:
            proc = run_subprocess_bounded(
                cmd,
                cwd=workspace.root,
                timeout=min(task.timeout_seconds, 120),
            )
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            command_outputs[cmd_template] = combined[-2000:]
            if proc.returncode != 0:
                violations.append(
                    f"Required command failed (exit {proc.returncode}): {cmd_template}"
                )
        except subprocess.TimeoutExpired:
            violations.append(f"Required command timed out: {cmd_template}")

    return ContractCheckResult(
        passed=not violations,
        violations=violations,
        changed_files=changed,
        command_outputs=command_outputs,
    )
