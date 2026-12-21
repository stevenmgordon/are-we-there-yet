"""Out-of-workspace hidden grader execution with isolated Python/pytest startup."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from awty.contract import format_command
from awty.models import GradeResult, TaskSpec
from awty.proc import run_subprocess_bounded
from awty.sandbox import DockerSandboxConfig, run_in_docker_sandbox
from awty.workspace import IsolatedWorkspace

_PYTEST_HIJACK_FILES = ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")

# Invoked with `python -I` (isolated mode: CWD is excluded from sys.path) so an
# agent-written root `pytest.py`, `sitecustomize.py`, or stdlib-shadowing module
# cannot intercept `import pytest`. The staged repo is appended to the END of
# sys.path only after pytest and stdlib have already loaded.
_PYTEST_ISOLATED_BOOTSTRAP = (
    "import sys, pytest; "
    "repo = sys.argv[1]; "
    "sys.path.append(repo) if repo not in sys.path else None; "
    "raise SystemExit(pytest.main(sys.argv[2:]))"
)


def _harden_pytest_command(
    cmd: list[str],
    staged_repo: Path,
    hidden_dest: Path,
    *,
    container_repo_path: str | None = None,
) -> tuple[list[str], dict[str, str] | None]:
    """Isolate hidden pytest runs from root module shadowing and pytest config hijacking."""
    pytest_idx: int | None = None
    for idx, token in enumerate(cmd):
        if token == "pytest" or token.endswith("/pytest") or token.endswith("\\pytest"):
            pytest_idx = idx
            break
    if pytest_idx is None:
        return cmd, None

    # Remove any agent-injected pytest config or conftest hooks at the staged repo root.
    for fname in _PYTEST_HIJACK_FILES:
        candidate = staged_repo / fname
        if candidate.is_file():
            candidate.unlink()

    isolated_ini = hidden_dest / "__awty_pytest.ini"
    isolated_ini.write_text("[pytest]\n", encoding="utf-8")

    if container_repo_path is not None:
        python_exe = "python3"
        repo_arg = container_repo_path
        ini_arg = f"{container_repo_path.rstrip('/')}/__awty_hidden__/__awty_pytest.ini"
    else:
        # Resolve Python interpreter (`{python} -m pytest ...` -> `python_exe`).
        python_exe = cmd[0] if pytest_idx >= 2 and cmd[pytest_idx - 1] == "-m" else sys.executable
        repo_arg = str(staged_repo)
        ini_arg = str(isolated_ini)

    pytest_args = [
        "--noconftest",
        "-c",
        ini_arg,
        "-o",
        "addopts=",
        *cmd[pytest_idx + 1 :],
    ]
    hardened_cmd = [
        python_exe,
        "-I",
        "-c",
        _PYTEST_ISOLATED_BOOTSTRAP,
        repo_arg,
        *pytest_args,
    ]
    if container_repo_path is not None:
        return hardened_cmd, {
            "PYTHONSAFEPATH": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    env = dict(os.environ)
    env["PYTHONSAFEPATH"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return hardened_cmd, env


def grade_workspace(
    task: TaskSpec,
    workspace: IsolatedWorkspace,
    *,
    docker_grader_image: str | None = None,
) -> GradeResult:
    """Copy the candidate workspace and inject hidden grader files into a separate temp dir.

    When `docker_grader_image` is provided, executes the hidden grader inside a hardened
    Docker container (`--network=none --cap-drop=ALL --read-only`) mounting only the staged
    grading copy at `/grade`. Otherwise executes locally with `python -I` (`PYTHONSAFEPATH=1`),
    `--noconftest`, and an isolated `pytest.ini`.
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

        container_repo_path = "/grade" if docker_grader_image else None
        cmd, env = _harden_pytest_command(
            format_command(task.hidden_grader_command),
            staged_repo=staged_repo,
            hidden_dest=hidden_dest,
            container_repo_path=container_repo_path,
        )
        try:
            if docker_grader_image:
                proc = run_in_docker_sandbox(
                    DockerSandboxConfig(image=docker_grader_image),
                    host_mount_dir=staged_repo,
                    container_workdir="/grade",
                    inner_cmd=cmd,
                    timeout=min(task.timeout_seconds, 180),
                    env_vars=env,
                )
            else:
                proc = run_subprocess_bounded(
                    cmd,
                    cwd=staged_repo,
                    env=env,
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
