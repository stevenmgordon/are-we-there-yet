"""Out-of-workspace tamper-proof hidden grader execution."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from awty.contract import format_command
from awty.models import GradeResult, TaskSpec
from awty.proc import run_subprocess_bounded
from awty.workspace import IsolatedWorkspace


def grade_workspace(task: TaskSpec, workspace: IsolatedWorkspace) -> GradeResult:
    """Copy the candidate workspace and inject hidden grader files into a separate temp dir.

    Running the hidden grader outside the agent's workspace guarantees the agent
    can never read, weaken, or delete hidden verification tests.
    """
    visible_passed: bool | None = None
    if task.visible_check_command:
        vis_cmd = format_command(task.visible_check_command)
        try:
            vis_proc = run_subprocess_bounded(
                vis_cmd,
                cwd=workspace.root,
                timeout=min(task.timeout_seconds, 120),
            )
            visible_passed = vis_proc.returncode == 0
        except subprocess.TimeoutExpired:
            visible_passed = False

    grade_root = Path(tempfile.mkdtemp(prefix="awty_grade_"))
    staged_repo = grade_root / "repo"
    start = time.perf_counter()
    try:
        shutil.copytree(
            workspace.root,
            staged_repo,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
        )
        hidden_dest = staged_repo / "__awty_hidden__"
        shutil.copytree(task.hidden_grader_dir, hidden_dest)

        cmd = format_command(task.hidden_grader_command)
        try:
            proc = run_subprocess_bounded(
                cmd,
                cwd=staged_repo,
                timeout=min(task.timeout_seconds, 180),
            )
            duration = round(time.perf_counter() - start, 3)
            return GradeResult(
                passed=proc.returncode == 0,
                exit_code=proc.returncode,
                duration_seconds=duration,
                stdout=proc.stdout[-4000:],
                stderr=proc.stderr[-4000:],
                visible_check_passed=visible_passed,
            )
        except subprocess.TimeoutExpired as exc:
            duration = round(time.perf_counter() - start, 3)
            return GradeResult(
                passed=False,
                exit_code=124,
                duration_seconds=duration,
                stdout=str(exc.stdout or "")[-2000:],
                stderr="Hidden grader timed out.",
                visible_check_passed=visible_passed,
            )
    finally:
        shutil.rmtree(grade_root, ignore_errors=True)
