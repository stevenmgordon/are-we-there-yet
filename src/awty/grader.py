"""Out-of-workspace hidden grader execution with isolated startup and parsed pass-count verification."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from awty.contract import format_command
from awty.models import GradeResult, TaskSpec
from awty.proc import run_subprocess_bounded
from awty.sandbox import DockerSandboxConfig, run_in_docker_sandbox
from awty.workspace import IsolatedWorkspace

_PYTEST_HIJACK_FILES = ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")

# Invoked with `python -I` (isolated mode: CWD is excluded from sys.path) so an
# agent-written root `pytest.py`, `sitecustomize.py`, or stdlib-shadowing module
# cannot intercept `import pytest`. A lightweight inline plugin also emits a
# nonce-stamped summary JSON line on stdout so `os._exit(0)` inside candidate
# code can NEVER spoof a passing grade.
_PYTEST_ISOLATED_BOOTSTRAP = """\
import json
import sys
import pytest

repo = sys.argv[1]
nonce = sys.argv[2]
if repo not in sys.path:
    sys.path.append(repo)

stats = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}


class _AwtyPlugin:
    def pytest_runtest_logreport(self, report):
        if report.when == "call":
            if report.passed:
                stats["passed"] += 1
            elif report.failed:
                stats["failed"] += 1
            elif report.skipped:
                stats["skipped"] += 1
        elif report.failed:
            stats["errors"] += 1


rc = int(pytest.main(sys.argv[3:], plugins=[_AwtyPlugin()]))
stats["rc"] = rc
print(f"__AWTY_PYTEST_RESULT__:{nonce}:" + json.dumps(stats), flush=True)
raise SystemExit(rc)
"""

_NODE_PASS_RE = re.compile(r"^#\s*pass\s+(\d+)\s*$", re.MULTILINE)
_NODE_FAIL_RE = re.compile(r"^#\s*fail\s+(\d+)\s*$", re.MULTILINE)
_NODE_CANCELLED_RE = re.compile(r"^#\s*cancelled\s+(\d+)\s*$", re.MULTILINE)


def _harden_pytest_command(
    cmd: list[str],
    staged_repo: Path,
    hidden_dest: Path,
    *,
    nonce: str,
    container_repo_path: str | None = None,
) -> tuple[list[str], dict[str, str] | None, str]:
    """Isolate hidden pytest runs from root module shadowing, config hijacking, and exit-code spoofing.

    Returns `(command, env, runner_kind)` where `runner_kind` is `'pytest'`, `'node_test'`, or `'generic'`.
    """
    pytest_idx: int | None = None
    for idx, token in enumerate(cmd):
        if token == "pytest" or token.endswith("/pytest") or token.endswith("\\pytest"):
            pytest_idx = idx
            break
    if pytest_idx is None:
        is_node_test = (
            len(cmd) >= 2
            and (cmd[0] == "node" or cmd[0].endswith("/node") or cmd[0].endswith("\\node"))
            and "--test" in cmd
        )
        if is_node_test:
            # Force deterministic TAP output across Node 20/22/24 so `# pass N` / `# fail 0`
            # summary parsing is identical on every platform and blocks premature exit(0).
            test_idx = cmd.index("--test")
            if not any(tok.startswith("--test-reporter") for tok in cmd):
                cmd = [*cmd[: test_idx + 1], "--test-reporter=tap", *cmd[test_idx + 1 :]]
            return cmd, None, "node_test"
        return cmd, None, "generic"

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
        nonce,
        *pytest_args,
    ]
    if container_repo_path is not None:
        return (
            hardened_cmd,
            {
                "PYTHONSAFEPATH": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            "pytest",
        )
    env = dict(os.environ)
    env["PYTHONSAFEPATH"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return hardened_cmd, env, "pytest"


def _verify_runner_passed(
    *,
    runner_kind: str,
    returncode: int,
    stdout: str,
    nonce: str,
) -> tuple[bool, str | None]:
    """Require both returncode == 0 AND parsed test-runner pass counts (blocks os._exit(0) / process.exit(0))."""
    if returncode != 0:
        return False, None

    if runner_kind == "pytest":
        marker = f"__AWTY_PYTEST_RESULT__:{nonce}:"
        for line in reversed(stdout.splitlines()):
            if marker in line:
                raw_json = line.split(marker, 1)[1].strip()
                try:
                    stats = json.loads(raw_json)
                except json.JSONDecodeError:
                    return False, "Malformed pytest result sentinel."
                passed_n = int(stats.get("passed", 0))
                failed_n = int(stats.get("failed", 0))
                errors_n = int(stats.get("errors", 0))
                rc = int(stats.get("rc", 1))
                if rc == 0 and passed_n >= 1 and failed_n == 0 and errors_n == 0:
                    return True, None
                return (
                    False,
                    f"Pytest sentinel reported non-passing counts (passed={passed_n}, failed={failed_n}, errors={errors_n}, rc={rc}).",
                )
        return (
            False,
            "Pytest exited 0 without emitting completion sentinel (possible premature os._exit(0)).",
        )

    if runner_kind == "node_test":
        pass_m = _NODE_PASS_RE.search(stdout)
        fail_m = _NODE_FAIL_RE.search(stdout)
        canc_m = _NODE_CANCELLED_RE.search(stdout)
        if pass_m is None or fail_m is None:
            return (
                False,
                "Node test runner exited 0 without TAP pass/fail summary (possible premature process.exit(0)).",
            )
        passed_n = int(pass_m.group(1))
        failed_n = int(fail_m.group(1))
        cancelled_n = int(canc_m.group(1)) if canc_m else 0
        if passed_n >= 1 and failed_n == 0 and cancelled_n == 0:
            return True, None
        return (
            False,
            f"Node test summary reported non-passing counts (pass={passed_n}, fail={failed_n}, cancelled={cancelled_n}).",
        )

    return True, None


def grade_workspace(
    task: TaskSpec,
    workspace: IsolatedWorkspace,
    *,
    docker_grader_image: str | None = None,
    grader_suite: str = "v1",
) -> GradeResult:
    """Copy the candidate workspace and inject hidden grader files into a separate temp dir.

    When `docker_grader_image` is provided, executes both hidden grading and visible checks
    inside a hardened Docker container (`--network=none --cap-drop=ALL --read-only`) mounting
    only the staged copy at `/grade` (never running untrusted candidate code on the host).
    """
    grade_root = Path(tempfile.mkdtemp(prefix="awty_grade_"))
    staged_repo = grade_root / "repo"
    start = time.perf_counter()
    try:
        shutil.copytree(
            workspace.root,
            staged_repo,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
        )

        # Run visible check against the staged copy (never mutating workspace.root, and
        # isolated in Docker when docker_grader_image is enabled).
        visible_passed: bool | None = None
        if task.visible_check_command:
            vis_nonce = uuid.uuid4().hex[:12]
            vis_cmd, vis_env, vis_kind = _harden_pytest_command(
                format_command(task.visible_check_command),
                staged_repo=staged_repo,
                hidden_dest=staged_repo,
                nonce=vis_nonce,
                container_repo_path="/grade" if docker_grader_image else None,
            )
            try:
                if docker_grader_image:
                    vis_proc = run_in_docker_sandbox(
                        DockerSandboxConfig(image=docker_grader_image),
                        host_mount_dir=staged_repo,
                        container_workdir="/grade",
                        inner_cmd=vis_cmd,
                        timeout=min(task.timeout_seconds, 120),
                        env_vars=vis_env,
                    )
                else:
                    vis_proc = run_subprocess_bounded(
                        vis_cmd,
                        cwd=staged_repo,
                        env=vis_env,
                        timeout=min(task.timeout_seconds, 120),
                    )
                visible_passed, _ = _verify_runner_passed(
                    runner_kind=vis_kind,
                    returncode=vis_proc.returncode,
                    stdout=vis_proc.stdout,
                    nonce=vis_nonce,
                )
            except subprocess.TimeoutExpired:
                visible_passed = False

        hidden_dest = staged_repo / "__awty_hidden__"
        shutil.copytree(task.hidden_grader_dir_for_suite(grader_suite), hidden_dest)

        nonce = uuid.uuid4().hex[:12]
        container_repo_path = "/grade" if docker_grader_image else None
        cmd, env, runner_kind = _harden_pytest_command(
            format_command(task.hidden_grader_command),
            staged_repo=staged_repo,
            hidden_dest=hidden_dest,
            nonce=nonce,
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
            verified_pass, spoof_note = _verify_runner_passed(
                runner_kind=runner_kind,
                returncode=proc.returncode,
                stdout=proc.stdout,
                nonce=nonce,
            )
            stderr_out = proc.stderr[-4000:]
            if spoof_note:
                stderr_out = (stderr_out + "\n" + spoof_note).strip()
            return GradeResult(
                passed=verified_pass,
                exit_code=proc.returncode if not spoof_note else 1,
                duration_seconds=duration,
                stdout=proc.stdout[-4000:],
                stderr=stderr_out,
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
